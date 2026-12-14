"""The investigation transition and provider admission use the same allowance."""

import pytest

from app.agent.budget import output_allowance, preserve_patch_reserve


@pytest.mark.parametrize("allowance", [-1, 0, 141, 255, 256, 257, 4096])
def test_reserve_guard_matches_model_admission_at_minimum_output(allowance):
    # Keep the real job's last observed request size; vary remaining headroom.
    spent = 50000 - 25000 - 5817 - 2048 - allowance
    state = {
        "token_usage": {"total_tokens": spent},
        "_runtime": {"last_model_usage": {"total_tokens": 5817}},
    }
    assert preserve_patch_reserve(state) == (allowance < 256)
    if allowance < 256:
        with pytest.raises(RuntimeError, match="Insufficient token allowance"):
            output_allowance(state, "investigate")
    else:
        assert output_allowance(state, "investigate") == allowance
    # A stopped investigation can still use its unchanged 25k patch reserve.
    assert output_allowance(state, "generate_patch") == 4096
