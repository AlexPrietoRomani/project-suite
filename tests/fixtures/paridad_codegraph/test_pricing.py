from pricing import classify_order


def test_classify_order():
    assert classify_order(120) == "large"
