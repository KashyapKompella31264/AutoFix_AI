"""Simple off-by-one bug fixture for testing."""

def sum_first_n(n: int) -> int:
    """Sum of first n positive integers."""
    total = 0
    for i in range(n):  # BUG: should be range(1, n+1) or range(n+1)
        total += i
    return total


def find_max(numbers: list[int]) -> int:
    """Find maximum in list."""
    if not numbers:
        raise ValueError("Empty list")
    max_val = numbers[0]
    for i in range(1, len(numbers) - 1):  # BUG: should be len(numbers)
        if numbers[i] > max_val:
            max_val = numbers[i]
    return max_val