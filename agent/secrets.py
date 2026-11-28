"""Secrets live only in Windows Credential Manager (keyring service 'etf_agent'), never in the repo or logs.

Store one from your own terminal (input is hidden):
    .venv\\Scripts\\python -m agent.secrets set CLAUDE_CODE_OAUTH_TOKEN
"""
import getpass
import sys

import keyring

SERVICE = "etf_agent"


def get_secret(name: str) -> str:
    value = keyring.get_password(SERVICE, name)
    if value is None:
        raise KeyError(f"secret {name} is not stored in Windows Credential Manager (service {SERVICE})")
    return value


def set_secret(name: str, value: str) -> None:
    keyring.set_password(SERVICE, name, value)


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "set":
        print("usage: python -m agent.secrets set <NAME>")
        return 2
    value = getpass.getpass(f"{argv[1]} (input hidden): ").strip()
    if not value:
        print("nothing stored")
        return 1
    set_secret(argv[1], value)
    print(f"stored {argv[1]} in Windows Credential Manager")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
