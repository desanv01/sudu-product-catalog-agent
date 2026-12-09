"""Record stdin and CLI output from one real catalog session in order."""

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path


DEMOS = Path(__file__).resolve().parents[1]
PROMPT = "\nYou> "


def record(command: list[str], inputs: list[str]) -> str:
    environment = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"}
    transcript: list[str] = []
    line: list[str] = []
    messages = iter(inputs + ["/exit"])
    with subprocess.Popen(
        command, cwd=DEMOS.parent, env=environment, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
    ) as proc:
        for char in iter(lambda: proc.stdout.read(1), ""):
            transcript.append(char)
            line.append(char)
            if char == "\n":
                print("".join(line), end="", flush=True)
                line.clear()
            if transcript[-len(PROMPT):] != list(PROMPT):
                continue
            try:
                message = next(messages)
            except StopIteration:
                proc.stdin.close()
                continue
            print("".join(line) + message, flush=True)
            line.clear()
            transcript.append(message + "\n")
            proc.stdin.write(message + "\n")
            proc.stdin.flush()
        print("".join(line), end="", flush=True)
        status = proc.wait()
    if status or next(messages, None) is not None:
        raise SystemExit(f"Catalog session did not finish the requested turns (exit {status}).")
    return "".join(transcript)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo", choices=("ambiguity", "batch-merge", "error-unchanged"))
    parser.add_argument("turns", nargs="+", help="One quoted positional argument per user turn")
    parser.add_argument("--provider", choices=("deepseek", "openai", "anthropic"))
    parser.add_argument("--model")
    args = parser.parse_args()
    if any("\n" in turn or "\r" in turn or turn.strip().casefold() in ("", "/quit", "/exit") for turn in args.turns):
        parser.error("provide nonempty single-line turns. The recorder ends the session automatically")

    executable = Path(sys.executable)
    if executable.is_relative_to(DEMOS.parent):
        executable = executable.relative_to(DEMOS.parent)
    command = [str(executable), "-m", "sudu_catalog", "--trace"]
    if args.provider:
        command.extend(["--provider", args.provider])
    if args.model:
        command.extend(["--model", args.model])
    output = record(command, args.turns)
    command_text = subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)
    destination = DEMOS / "capture" / f"{args.demo}.json"
    destination.parent.mkdir(exist_ok=True)
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(json.dumps({"runs": [{
        "id": "cli", "command": command_text, "output": output, "exitCode": 0,
    }]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(destination)
    print(f"Saved {destination.relative_to(DEMOS.parent)}")


if __name__ == "__main__":
    main()
