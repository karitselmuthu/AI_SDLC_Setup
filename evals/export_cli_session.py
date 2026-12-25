"""Export the exact CLI prompt and model message from one Claude session transcript.

Usage: python3 evals/export_cli_session.py SESSION.jsonl OUTPUT.json
The CLI's internal system blobs can contain personal auto-memory; this export records
whether one was present without copying its contents.
"""
import json
import pathlib
import sys


def export(source):
    events = [json.loads(line) for line in pathlib.Path(source).read_text().splitlines()]
    user = next(event for event in events if event.get("type") == "user")
    assistant = next(event for event in events if event.get("type") == "assistant")
    blobs = [event for event in events if event.get("type") == "api-request-blob"]
    return dict(
        prompt=user["message"]["content"],
        raw_model_message=assistant["message"],
        requested_model=assistant.get("requestedModel"),
        auto_memory_injected=any("Auto-memory is shown below" in str(event.get("message", {}).get("content", "")) for event in blobs),
    )


if __name__ == "__main__":
    if len(sys.argv) < 3 or len(sys.argv[1:]) % 2:
        sys.exit("usage: export_cli_session.py SESSION.jsonl OUTPUT.json [SESSION.jsonl OUTPUT.json ...]")
    for source, target in zip(sys.argv[1::2], sys.argv[2::2]):
        output = pathlib.Path(target)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(export(source), indent=2) + "\n")
