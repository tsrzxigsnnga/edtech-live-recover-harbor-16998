# Isolated Blind Model Trial Report

## Protocol

This trial ran an independent external AI model (`gpt-6.3-astra` via OpenAI Codex CLI `--json`) inside a physically isolated clean-room workspace containing only the starter source tree and task environment. Hidden tests, solutions, checkpoints, and audit files were absent during every model turn and were never shown or applied to the trial workspace.

## Measured Results

| Step | Stage | Model | Input / Output Tokens (API Metered) | Wall Time | Outcome |
| ---: | :--- | :--- | :--- | ---: | :--- |
| 1 | blind_model_attempt_M1 | gpt-6.3-astra | 18004 / 857 | 21.701 s | edited 1 file(s) |
| 2 | blind_model_attempt_M2 | gpt-6.3-astra | 19905 / 63 | 5.961 s | edited 0 file(s) |
| 3 | blind_model_attempt_M3 | gpt-6.3-astra | 19285 / 60 | 5.898 s | edited 0 file(s) |
| 4 | blind_model_attempt_M4 | gpt-6.3-astra | 19692 / 1222 | 30.081 s | edited 1 file(s) |
| 5 | blind_model_live_grading | gpt-6.3-astra (cumulative clean-room diff) | 0 / 0 | 46.348 s | exit 1; FAILED tests/test_outputs.py::test_end_to_end_reversed_rooms_and_concurrent_recovery / 30 failed, 38 passed in 11.14s |

## Calibration Summary

- Total API-metered tokens consumed: `76886` input tokens, `2202` output tokens.
- Distinct files modified autonomously by the blind model: `2` (`environment/app/quiz_poll_broker.py, environment/app/recording_stitcher.py`).
- Complete unified diff preserved in `audit/model_trial_diff.patch` (`10367` bytes), verified clean with `git apply --check`.
- Final blind model live grading outcome: `exit 1` (`exit 1; FAILED tests/test_outputs.py::test_end_to_end_reversed_rooms_and_concurrent_recovery | 30 failed, 38 passed in 11.14s`).
