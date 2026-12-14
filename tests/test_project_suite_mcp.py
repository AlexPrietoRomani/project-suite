#!/usr/bin/env python3
"""Pruebas del servidor MCP (subproceso real stdio) y de suite.py graph/memory."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
MCP_SCRIPT = SCRIPTS_DIR / "project_suite_mcp.py"
SUITE_SCRIPT = SCRIPTS_DIR / "suite.py"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import project_suite_mcp  # noqa: E402

SECRET_TOKEN = "secretoxyz"


def _write(path: Path, content: str) -> None:
    """Crea un archivo de prueba creando sus directorios padre."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _make_repo(repo: Path) -> None:
    """Crea un repo Python minimo: a.py(run) llama a b.bar; main llama a run."""
    _write(repo / "b.py", "def bar(value):\n    return value + 1\n")
    _write(
        repo / "a.py",
        "from b import bar\n\n\n"
        "def run():\n"
        "    return bar(1)\n\n\n"
        "def main():\n"
        "    return run()\n",
    )


class McpClient:
    """Cliente MCP minimo por subproceso con framing Content-Length o NDJSON."""

    def __init__(self, repo: Path, memory_db: Path, graph_db: Path) -> None:
        self._proc = subprocess.Popen(
            [
                sys.executable,
                str(MCP_SCRIPT),
                "--root",
                str(repo),
                "--memory-db",
                str(memory_db),
                "--graph-db",
                str(graph_db),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert self._proc.stdin is not None and self._proc.stdout is not None

    def close(self) -> None:
        """Cierra stdin y espera la salida limpia del servidor."""
        proc = self._proc
        if proc.poll() is None:
            assert proc.stdin is not None
            proc.stdin.close()
            proc.wait(timeout=30)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None and not stream.closed:
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass

    def send_cl(self, payload: dict, separator: bytes = b"\r\n\r\n") -> None:
        """Envia un mensaje con framing Content-Length."""
        body = json.dumps(payload).encode("utf-8")
        header = b"Content-Length: " + str(len(body)).encode("ascii")
        assert self._proc.stdin is not None
        self._proc.stdin.write(header + separator + body)
        self._proc.stdin.flush()

    def read_cl(self) -> dict:
        """Lee una respuesta con framing Content-Length (headers `\r\n` o `\n`)."""
        proc = self._proc
        assert proc.stdout is not None
        content_length: int | None = None
        while True:
            line = proc.stdout.readline()
            if not line:
                raise AssertionError("EOF inesperado esperando cabeceras MCP")
            if line in (b"\r\n", b"\n"):
                break
            if line.lower().startswith(b"content-length:"):
                content_length = int(line.split(b":", 1)[1].strip())
        assert content_length is not None, "respuesta sin Content-Length"
        body = proc.stdout.read(content_length)
        return json.loads(body.decode("utf-8"))

    def send_ndjson(self, payload: dict) -> None:
        """Envia un mensaje delimitado por linea JSON."""
        assert self._proc.stdin is not None
        self._proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
        self._proc.stdin.flush()

    def read_ndjson(self) -> dict:
        """Lee una respuesta delimitada por linea JSON."""
        assert self._proc.stdout is not None
        line = self._proc.stdout.readline()
        if not line:
            raise AssertionError("EOF inesperado esperando respuesta NDJSON")
        return json.loads(line.decode("utf-8"))

    def call(self, request_id: int, tool: str, arguments: dict) -> dict:
        """Envia un tools/call en formato Content-Length y devuelve el resultado."""
        self.send_cl(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            }
        )
        response = self.read_cl()
        self_last_id = response.get("id")
        assert self_last_id == request_id, f"id inesperado: {response!r}"
        return response["result"]

    def stderr_text(self) -> str:
        """Devuelve el stderr capturado del subproceso."""
        assert self._proc.stderr is not None
        return self._proc.stderr.read().decode("utf-8", errors="replace")


def _text_of(result: dict) -> str:
    """Extrae el texto del primer bloque de contenido de un resultado de tool."""
    return result["content"][0]["text"]


class TestMcpContentLength(unittest.TestCase):
    """Protocolo MCP como subproceso real con framing Content-Length."""

    def test_flujo_completo_initialize_tools_y_ctx(self) -> None:
        """initialize -> tools/list -> remember -> search -> detail -> graph."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            _make_repo(repo)
            client = McpClient(repo, base / "memory.db", base / "graph.db")
            try:
                client.send_cl(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}},
                    }
                )
                init = client.read_cl()
                self.assertEqual(init["id"], 1)
                result = init["result"]
                self.assertEqual(result["protocolVersion"], "2024-11-05")
                self.assertEqual(result["capabilities"], {"tools": {}})
                self.assertEqual(result["serverInfo"]["name"], "project-suite-ctx")
                self.assertEqual(result["serverInfo"]["version"], "1.16.0")

                # La notificacion no debe producir respuesta: el siguiente
                # mensaje legible debe ser la respuesta al ping.
                client.send_cl({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
                client.send_cl(
                    {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                    separator=b"\n\n",
                )
                ping = client.read_cl()
                self.assertEqual(ping["id"], 2)
                self.assertEqual(ping["result"], {})

                client.send_cl({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
                tools = client.read_cl()["result"]["tools"]
                self.assertEqual(
                    [tool["name"] for tool in tools],
                    ["ctx_search", "ctx_detail", "ctx_graph", "ctx_remember"],
                )
                for tool in tools:
                    self.assertIn("inputSchema", tool)

                remembered = client.call(
                    4,
                    "ctx_remember",
                    {
                        "kind": "incident",
                        "title": "Timeout WAL en Windows",
                        "body": f"El timeout aparecio con {SECRET_TOKEN} al abrir la DB.",
                        "cue": "timeout al abrir sqlite",
                        "anchors": ["a.py::run"],
                        "scope": "local",
                    },
                )
                self.assertNotIn("isError", remembered)
                payload = json.loads(_text_of(remembered))
                memory_id = payload["id"]
                self.assertIsInstance(memory_id, int)
                self.assertFalse(payload["deduplicated"])
                self.assertEqual(payload["scope"], "local")

                # Dedup idempotente: mismo contenido, mismo id.
                again = client.call(
                    5,
                    "ctx_remember",
                    {
                        "kind": "incident",
                        "title": "Timeout WAL en Windows",
                        "body": f"El timeout aparecio con {SECRET_TOKEN} al abrir la DB.",
                        "cue": "timeout al abrir sqlite",
                        "anchors": ["a.py::run"],
                        "scope": "local",
                    },
                )
                payload_again = json.loads(_text_of(again))
                self.assertEqual(payload_again["id"], memory_id)
                self.assertTrue(payload_again["deduplicated"])

                searched = client.call(
                    6, "ctx_search", {"query": "timeout", "scope": "local", "limit": 8}
                )
                self.assertNotIn("isError", searched)
                search_text = _text_of(searched)
                lines = [line for line in search_text.splitlines() if line.strip()]
                self.assertEqual(len(lines), 1)
                parts = [part.strip() for part in lines[0].split("|")]
                self.assertEqual(len(parts), 5)
                self.assertEqual(int(parts[0]), memory_id)
                float(parts[1])
                self.assertEqual(parts[2], "incident")
                self.assertEqual(parts[4], "Timeout WAL en Windows")
                self.assertNotIn(SECRET_TOKEN, search_text)

                detail = client.call(
                    7, "ctx_detail", {"ids": [memory_id], "scope": "local"}
                )
                self.assertNotIn("isError", detail)
                rows = json.loads(_text_of(detail))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["id"], memory_id)
                self.assertIn(SECRET_TOKEN, rows[0]["body"])

                graph = client.call(
                    8,
                    "ctx_graph",
                    {"action": "callers", "target": "run", "depth": 1, "scope": "local"},
                )
                self.assertNotIn("isError", graph)
                graph_text = _text_of(graph)
                self.assertIn("main", graph_text)
                self.assertIn(f"memories: {memory_id}", graph_text)

                impact = client.call(
                    9, "ctx_graph", {"action": "impact", "target": "b.py", "depth": 1}
                )
                impact_text = _text_of(impact)
                self.assertIn("a.py", impact_text)
                self.assertIn("run", impact_text)

                graph_combined = client.call(
                    10,
                    "ctx_graph",
                    {"action": "callers", "target": "a.py::run", "depth": 1, "scope": "local"},
                )
                self.assertNotIn("isError", graph_combined)
                self.assertIn(f"memories: {memory_id}", _text_of(graph_combined))
            finally:
                client.close()
            self.assertEqual(client._proc.returncode, 0)

    def test_ctx_graph_depth_por_defecto(self) -> None:
        """callers/callees sin depth = hop1; depth=2 incluye hop2; impact sin depth = 2."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            _make_repo(repo)
            client = McpClient(repo, base / "memory.db", base / "graph.db")
            try:
                client.send_cl({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
                tools = client.read_cl()["result"]["tools"]
                graph_tool = next(tool for tool in tools if tool["name"] == "ctx_graph")
                depth_schema = graph_tool["inputSchema"]["properties"]["depth"]
                self.assertIn(
                    "default 1 for callers/callees, 2 for impact",
                    depth_schema["description"],
                )

                default_callers = _text_of(
                    client.call(2, "ctx_graph", {"action": "callers", "target": "bar"})
                )
                self.assertIn("hop1", default_callers)
                self.assertIn("run", default_callers)
                self.assertNotIn("hop2", default_callers)
                self.assertNotIn("main", default_callers)

                deep_callers = _text_of(
                    client.call(
                        3, "ctx_graph", {"action": "callers", "target": "bar", "depth": 2}
                    )
                )
                self.assertIn("hop2", deep_callers)
                self.assertIn("main", deep_callers)

                default_callees = _text_of(
                    client.call(4, "ctx_graph", {"action": "callees", "target": "main"})
                )
                self.assertIn("hop1", default_callees)
                self.assertNotIn("hop2", default_callees)

                default_impact = _text_of(
                    client.call(5, "ctx_graph", {"action": "impact", "target": "bar"})
                )
                self.assertIn("hop2", default_impact)
                self.assertIn("main", default_impact)
            finally:
                client.close()
            self.assertEqual(client._proc.returncode, 0)

    def test_ctx_graph_incluye_codigo_full_y_truncado(self) -> None:
        """Los resultados callers llevan código numerado, full y aviso de presupuesto."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            _make_repo(repo)
            long_body = "".join("    value = 1234567890\n" for _ in range(1800))
            _write(
                repo / "a.py",
                "from b import bar\n\n\ndef run():\n"
                + long_body
                + "    return bar(1)\n\n\ndef main():\n    return run()\n",
            )
            client = McpClient(repo, base / "memory.db", base / "graph.db")
            try:
                default_text = _text_of(
                    client.call(1, "ctx_graph", {"action": "callers", "target": "bar"})
                )
                self.assertIn("code:", default_text)
                self.assertIn("4: def run():", default_text)
                self.assertNotIn("16:     value =", default_text)
                self.assertNotIn("truncated: true", default_text)

                full_text = _text_of(
                    client.call(
                        2,
                        "ctx_graph",
                        {"action": "callers", "target": "bar", "full": True},
                    )
                )
                self.assertIn("truncated: true", full_text)
                self.assertIn("truncation_note:", full_text)
                self.assertIn('"code": "4: def run():', full_text)
                self.assertIn("16:     value =", full_text)
            finally:
                client.close()
            self.assertEqual(client._proc.returncode, 0)

    def test_root_relativo_resuelve_cwd_de_worktree(self) -> None:
        """El root por defecto refleja el cwd real de la worktree actual."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            worktree = Path(tmp_dir) / "simulated-worktree"
            worktree.mkdir()
            with mock.patch.object(Path, "cwd", return_value=worktree):
                self.assertEqual(
                    project_suite_mcp._resolve_root(Path(".")),
                    worktree.resolve(),
                )

    def test_cl_con_bom_inicial(self) -> None:
        """BOM delante de la primera cabecera CL: respuesta en framing CL."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            _make_repo(repo)
            client = McpClient(repo, base / "memory.db", base / "graph.db")
            try:
                body = json.dumps(
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
                ).encode("utf-8")
                assert client._proc.stdin is not None
                client._proc.stdin.write(
                    b"\xef\xbb\xbfContent-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n" + body
                )
                client._proc.stdin.flush()
                init = client.read_cl()
                self.assertEqual(init["id"], 1)
                self.assertEqual(init["result"]["serverInfo"]["name"], "project-suite-ctx")
                client.send_cl({"jsonrpc": "2.0", "id": 2, "method": "ping"})
                self.assertEqual(client.read_cl()["id"], 2)
            finally:
                client.close()
            self.assertEqual(client._proc.returncode, 0)

    def test_cl_con_bom_en_segundo_mensaje(self) -> None:
        """BOM delante de la cabecera CL del 2.º mensaje: ambos responden en CL."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            _make_repo(repo)
            client = McpClient(repo, base / "memory.db", base / "graph.db")
            try:
                client.send_cl({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
                self.assertEqual(client.read_cl()["id"], 1)
                body = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}).encode("utf-8")
                assert client._proc.stdin is not None
                client._proc.stdin.write(
                    b"\xef\xbb\xbfContent-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n" + body
                )
                client._proc.stdin.flush()
                self.assertEqual(client.read_cl()["id"], 2)
            finally:
                client.close()
            self.assertEqual(client._proc.returncode, 0)

    def test_errores_limpios_con_iserror(self) -> None:
        """Tool y accion desconocidas devuelven isError sin caer el proceso."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            _make_repo(repo)
            client = McpClient(repo, base / "memory.db", base / "graph.db")
            try:
                unknown_tool = client.call(1, "ctx_inexistente", {})
                self.assertTrue(unknown_tool.get("isError"))
                self.assertIn("error", _text_of(unknown_tool).lower())

                bad_action = client.call(
                    2, "ctx_graph", {"action": "explode", "target": "run"}
                )
                self.assertTrue(bad_action.get("isError"))

                bad_remember = client.call(
                    3, "ctx_remember", {"kind": "otro", "title": "t", "body": "b"}
                )
                self.assertTrue(bad_remember.get("isError"))

                missing_target = client.call(4, "ctx_graph", {"action": "callers"})
                self.assertTrue(missing_target.get("isError"))

                # El proceso sigue vivo tras los errores.
                searched = client.call(5, "ctx_search", {"query": "nada", "scope": "local"})
                self.assertNotIn("isError", searched)

                client.send_cl({"jsonrpc": "2.0", "id": 99, "method": "bogus/method"})
                unknown_method = client.read_cl()
                self.assertEqual(unknown_method["id"], 99)
                self.assertEqual(unknown_method["error"]["code"], -32601)
            finally:
                client.close()
            self.assertEqual(client._proc.returncode, 0)


class TestMcpNdjson(unittest.TestCase):
    """Protocolo MCP como subproceso real con framing NDJSON."""

    def test_initialize_y_search_ndjson(self) -> None:
        """El mismo flujo basico funciona con JSON delimitado por linea."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            _make_repo(repo)
            client = McpClient(repo, base / "memory.db", base / "graph.db")
            try:
                client.send_ndjson(
                    {"jsonrpc": "2.0", "id": "init-1", "method": "initialize", "params": {}}
                )
                init = client.read_ndjson()
                self.assertEqual(init["id"], "init-1")
                self.assertEqual(init["result"]["serverInfo"]["name"], "project-suite-ctx")

                client.send_ndjson(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "ctx_remember",
                            "arguments": {
                                "kind": "pattern",
                                "title": "Reutilizar helpers timeout",
                                "body": "Un patron timeout conocido del repo.",
                                "scope": "local",
                            },
                        },
                    }
                )
                remembered = client.read_ndjson()["result"]
                self.assertNotIn("isError", remembered)
                memory_id = json.loads(_text_of(remembered))["id"]

                client.send_ndjson(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "ctx_search",
                            "arguments": {"query": "timeout", "scope": "local"},
                        },
                    }
                )
                searched = client.read_ndjson()["result"]
                self.assertNotIn("isError", searched)
                self.assertIn(str(memory_id), _text_of(searched))
                self.assertIn("Reutilizar helpers timeout", _text_of(searched))
            finally:
                client.close()
            self.assertEqual(client._proc.returncode, 0)

    def test_ndjson_con_bom_inicial(self) -> None:
        """BOM delante de initialize NDJSON: responden el 1.º y el 2.º mensaje."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            _make_repo(repo)
            client = McpClient(repo, base / "memory.db", base / "graph.db")
            try:
                assert client._proc.stdin is not None
                payload = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
                client._proc.stdin.write(b"\xef\xbb\xbf" + (json.dumps(payload) + "\n").encode("utf-8"))
                client._proc.stdin.flush()
                init = client.read_ndjson()
                self.assertEqual(init["id"], 1)
                self.assertEqual(init["result"]["serverInfo"]["name"], "project-suite-ctx")
                client.send_ndjson({"jsonrpc": "2.0", "id": 2, "method": "ping"})
                ping = client.read_ndjson()
                self.assertEqual(ping["id"], 2)
                self.assertEqual(ping["result"], {})
            finally:
                client.close()
            self.assertEqual(client._proc.returncode, 0)

    def test_ndjson_blancos_previos_y_bom(self) -> None:
        """Lineas en blanco antes del BOM del 1.er NDJSON: responden el 1.º y el 2.º."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            _make_repo(repo)
            client = McpClient(repo, base / "memory.db", base / "graph.db")
            try:
                assert client._proc.stdin is not None
                payload = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
                client._proc.stdin.write(b"\n\n\xef\xbb\xbf" + (json.dumps(payload) + "\n").encode("utf-8"))
                client._proc.stdin.flush()
                init = client.read_ndjson()
                self.assertEqual(init["id"], 1)
                self.assertEqual(init["result"]["serverInfo"]["name"], "project-suite-ctx")
                client.send_ndjson({"jsonrpc": "2.0", "id": 2, "method": "ping"})
                self.assertEqual(client.read_ndjson()["id"], 2)
            finally:
                client.close()
            self.assertEqual(client._proc.returncode, 0)

    def test_ndjson_con_bom_en_segundo_mensaje(self) -> None:
        """BOM solo delante del 2.º NDJSON: responden ambos mensajes."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            repo = base / "repo"
            repo.mkdir()
            _make_repo(repo)
            client = McpClient(repo, base / "memory.db", base / "graph.db")
            try:
                client.send_ndjson({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
                self.assertEqual(client.read_ndjson()["id"], 1)
                assert client._proc.stdin is not None
                payload = {"jsonrpc": "2.0", "id": 2, "method": "ping"}
                client._proc.stdin.write(b"\xef\xbb\xbf" + (json.dumps(payload) + "\n").encode("utf-8"))
                client._proc.stdin.flush()
                ping = client.read_ndjson()
                self.assertEqual(ping["id"], 2)
                self.assertEqual(ping["result"], {})
            finally:
                client.close()
            self.assertEqual(client._proc.returncode, 0)


class TestSuiteGraphMemory(unittest.TestCase):
    """`suite.py graph/memory` delegan en code_graph.py y memory_store.py."""

    def _run_suite(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        """Ejecuta suite.py como subproceso y captura su salida."""
        return subprocess.run(
            [sys.executable, str(SUITE_SCRIPT), *args],
            cwd=str(cwd or ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def test_graph_help(self) -> None:
        """`suite.py graph --help` muestra los subcomandos de code_graph."""
        completed = self._run_suite("graph", "--help")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("index", completed.stdout)
        self.assertIn("callers", completed.stdout)

    def test_memory_help(self) -> None:
        """`suite.py memory --help` muestra los subcomandos de memory_store."""
        completed = self._run_suite("memory", "--help")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        output = completed.stdout.lower()
        self.assertIn("search", output)
        self.assertIn("migrate", output)

    def test_memory_migrate_dry_run(self) -> None:
        """`suite.py memory migrate --dry-run` no escribe y reporta dry_run."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = Path(tmp_dir)
            completed = self._run_suite(
                "memory", "--root", str(repo), "migrate", "--dry-run"
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            payload = json.loads(completed.stdout.strip().splitlines()[-1])
            self.assertTrue(payload["dry_run"])


if __name__ == "__main__":
    unittest.main()
