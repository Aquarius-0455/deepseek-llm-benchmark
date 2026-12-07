from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
SECRET_FILE = ROOT / ".env"
EXAMPLE_FILE = ROOT / ".env.example"
SKIP_DIRS = {
    ".git",
    ".npm-cache",
    ".promptfoo",
    ".promptfoo-cache",
    "node_modules",
    "__pycache__",
}
TEXT_SUFFIXES = {
    ".csv",
    ".html",
    ".js",
    ".json",
    ".jsonl",
    ".log",
    ".md",
    ".ps1",
    ".py",
    ".txt",
    ".yaml",
    ".yml",
}


def read_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = stripped.split("=", 1)
        value = value.strip().strip("\"'")
        if value:
            values[name.strip()] = value
    return values


def main() -> None:
    configured = read_values(SECRET_FILE)
    example = read_values(EXAMPLE_FILE)
    leaked_example_names = sorted(
        name for name in example
        if re.search(r"(?:KEY|TOKEN|SECRET|PASSWORD)", name, re.IGNORECASE)
    )
    if leaked_example_names:
        raise SystemExit(
            "Non-empty values found in .env.example: "
            + ", ".join(leaked_example_names)
        )

    secrets = {
        value
        for name, value in configured.items()
        if len(value) >= 8
        and re.search(
            r"(?:KEY|TOKEN|SECRET|PASSWORD)",
            name,
            re.IGNORECASE,
        )
    }
    leak_paths: set[str] = set()

    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if path == SECRET_FILE or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if any(secret in text for secret in secrets):
            leak_paths.add(str(path.relative_to(ROOT)))

    if leak_paths:
        raise SystemExit(
            "API key material found outside .env: "
            + ", ".join(sorted(leak_paths))
        )

    print(
        f"Secret scan passed: {len(secrets)} configured values, "
        f"0 leaks in shareable project files."
    )


if __name__ == "__main__":
    main()
