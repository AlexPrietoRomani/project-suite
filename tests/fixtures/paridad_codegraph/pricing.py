def classify_order(total: float) -> str:
    """Clasifica un pedido para aplicar una tarifa de envío."""
    return "large" if total > 100 else "small"
