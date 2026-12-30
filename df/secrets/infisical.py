"""Infisical secret fetching.

Returns the secret's raw bytes and raises ``RuntimeError`` if the secret is
empty, so a misconfigured secret reference never silently overwrites something
with nothing.

The secret is fetched with ``infisical secrets get -o json`` and the whole of
stdout must parse as JSON holding exactly the requested secret; the value is
returned as stored, with no newline added. The strict parse is what guarantees
correctness: when the CLI finds its login session expired it runs
``infisical login`` as a child process that inherits stdout, so the login
messages land in the captured output ahead of the secret. Such output fails the
parse and is never returned. The fetch is then retried once, as the session
was renewed along the way.

Before fetching, the login state is checked and ``infisical login`` is launched
interactively (attached to the terminal, so its prompts stay visible) when not
logged in. This is only for a smooth login; correctness does not depend on it.
If the fetch still fails, the login state is checked again: a failure due to
not being logged in launches login and retries, while any other failure (e.g. a
wrong project_id) is surfaced without launching login.
"""

from __future__ import annotations

import json
import subprocess
import sys


def _infisical_secrets_get(name: str, project_id: str, env: str) -> subprocess.CompletedProcess[bytes]:
    # stderr はリダイレクトせず端末にそのまま出す(失敗時に infisical のエラーが見える)
    return subprocess.run(
        [
            "infisical", "secrets", "get", name,
            "--projectId", project_id,
            "--env", env,
            "-o", "json", "--silent",
        ],
        stdout=subprocess.PIPE,
        check=False,
    )


def _parse_secret(name: str, stdout: bytes) -> str | None:
    """stdout 全体が対象のシークレットちょうど 1 件の JSON なら値を返す。

    それ以外(ログイン時のメッセージの混入など)は None。値は加工しない。
    """
    try:
        data = json.loads(stdout)
    except ValueError:  # JSONDecodeError と UnicodeDecodeError の両方
        return None
    if not isinstance(data, list):
        return None
    matches = [
        item for item in data
        if isinstance(item, dict) and item.get("secretKey") == name
    ]
    if len(data) != 1 or len(matches) != 1:
        return None
    value = matches[0].get("secretValue")
    return value if isinstance(value, str) else None


def _infisical_logged_in() -> bool:
    return subprocess.run(
        ["infisical", "login", "status"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    ).returncode == 0


def _infisical_login() -> None:
    print("Infisical にログインしていません。`infisical login` を実行します。")
    if not sys.stdin.isatty():
        raise RuntimeError(
            "infisical login が必要です。`infisical login` を実行してから再実行してください。"
        )
    subprocess.run(["infisical", "login"], check=False)  # stdio をそのまま継承 = 対話ログイン可
    if not _infisical_logged_in():
        raise RuntimeError("infisical login に失敗しました。")


def _fetch(name: str, project_id: str, env: str) -> subprocess.CompletedProcess[bytes]:
    """取得し、終了コード 0 以外ならログイン状態に応じてログインして取得し直す。"""
    result = _infisical_secrets_get(name, project_id, env)
    if result.returncode != 0:
        if _infisical_logged_in():
            # 認証以外の失敗(project_id 誤りなど)。ログインを促さずそのまま伝える。
            raise RuntimeError(f"infisical secrets get {name} failed (exit {result.returncode})")
        _infisical_login()
        result = _infisical_secrets_get(name, project_id, env)
        if result.returncode != 0:
            raise RuntimeError(
                f"infisical secrets get {name} failed (exit {result.returncode}) even after logging in"
            )
    return result


def infisical_get(name: str, project_id: str, env: str) -> bytes:
    # 事前にログインしておく(対話ログインの案内を端末に見せるため)。正しさは下のパースが保証する。
    if not _infisical_logged_in():
        _infisical_login()

    value = _parse_secret(name, _fetch(name, project_id, env).stdout)
    if value is None:
        # セッション切れで CLI が自動ログインし、そのメッセージが stdout に混入した場合など。
        # ログインは済んでいるので 1 回だけ取得し直す。
        print(
            f"infisical secrets get {name} の出力を JSON として読めませんでした"
            "(ログイン時のメッセージの混入など)。取得し直します。",
            file=sys.stderr,
        )
        value = _parse_secret(name, _fetch(name, project_id, env).stdout)
        if value is None:
            raise RuntimeError(f"infisical secrets get {name} produced unparsable output")

    if not value:
        raise RuntimeError(f"infisical secrets get {name} produced an empty file")
    return value.encode()
