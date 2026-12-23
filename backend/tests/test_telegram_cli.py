"""NTF-03: lệnh ``ct-telegram``. Chỉ dùng máy chủ giả."""

from __future__ import annotations

import pytest

from crypto_trading.config.telegram import CHAT_VAR, TOKEN_VAR, load_telegram
from crypto_trading.notify import cli
from crypto_trading.ops.logging import _clear_registered_secrets_for_tests
from tests.telegram_server import CHAT, TOKEN, error, fake_telegram
from tests.wording import content

ENV = {TOKEN_VAR: TOKEN, CHAT_VAR: CHAT, "CT_BINANCE_ENV": "TESTNET"}


@pytest.fixture(autouse=True)
def _clean():
    yield
    _clear_registered_secrets_for_tests()


@pytest.fixture
def tg():
    with fake_telegram() as s:
        yield s


def said(n, text, chat=int(CHAT), kind="private"):
    return {"update_id": n, "message": {"text": text, "chat": {"id": chat, "type": kind}}}


def find(tg, wait=5.0):
    out: list[str] = []
    rc = cli.chat_id(load_telegram(ENV).token, base_url=tg.url, wait=wait, poll=0, code="483920",
                     say=out.append)
    return rc, "\n".join(out)


def test_finds_only_the_chat_that_sent_the_code(tg):
    tg.updates = [said(1, "/start", chat=111), said(2, "483921", chat=222),
                  {"update_id": 3, "edited_message": {}}, {"update_id": 4, "message": {"chat": 5}},
                  said(5, " 483920\n"), said(6, "483920", chat=333)]
    rc, out = find(tg)
    assert rc == 0 and f"{CHAT_VAR}={CHAT}" in out and "https://t.me/thu_bot" in out
    assert not any(x in out for x in ("111", "222", "333", TOKEN))


def test_old_messages_beyond_one_page(tg):
    tg.updates = [said(n, "rác", chat=111) for n in range(1, 251)] + [said(251, "483920")]
    assert find(tg)[0] == 0


def test_group_chat_is_refused(tg):
    tg.updates = [said(1, "483920", chat=-100123, kind="supergroup")]
    rc, out = find(tg, wait=0.3)
    assert rc == 1 and "chat riêng" in out and "-100123" not in out and "Hết giờ" in out


def test_code_is_random_each_time(tg):
    codes = set()
    for _ in range(3):
        out: list[str] = []
        cli.chat_id(load_telegram(ENV).token, base_url=tg.url, wait=0, say=out.append)
        codes.add(out[1].rsplit(": ", 1)[1])
    assert len(codes) == 3 and all(len(c) == 6 and c.isdigit() for c in codes)


@pytest.mark.parametrize("step,want", [
    (error(401), "Telegram không nhận token"), (error(404), "Telegram không nhận token"),
    (error(409), "chương trình khác"), (error(500), "HTTP_500"),
    ({"status": 200, "json": b"<html>"}, "LỖI"), ({"status": 200, "json": [1]}, "BAD_RESPONSE"),
    ({"status": 200, "json": {"ok": False, "result": {"username": "x"}}}, "BAD_RESPONSE"),
    ("cut", "LỖI")])
def test_chat_id_errors_are_explained_without_the_token(tg, step, want, capsys):
    tg.script = [step]
    assert cli.main(["chat-id"], ENV, tg.url) == 1
    out = "".join(capsys.readouterr())
    assert want in out and TOKEN not in out and tg.url not in out


def test_test_message(tg, capsys):
    assert cli.main(["test"], ENV, tg.url) == 0
    assert tg.got[0]["chat_id"] == int(CHAT)
    text = tg.got[0]["text"]
    assert text.startswith("🧪 TIN THỬ\n\n") and "không phải cảnh báo" in content(text)
    tg.script = [error(403)]
    assert cli.main(["test"], ENV, tg.url) == 1
    out = capsys.readouterr().out
    assert "bấm Start" in out and TOKEN not in out and CHAT not in out


@pytest.mark.parametrize("cmd,env,want", [
    ("test", {}, TOKEN_VAR), ("chat-id", {}, TOKEN_VAR), ("chat-id", {CHAT_VAR: CHAT}, TOKEN_VAR),
    ("chat-id", {TOKEN_VAR: "sai"}, "sai định dạng"), ("test", {TOKEN_VAR: TOKEN}, "chat-id"),
    ("test", {TOKEN_VAR: TOKEN, CHAT_VAR: "-100123"}, "số dương")])
def test_missing_or_bad_config_sends_nothing(tg, cmd, env, want, capsys):
    assert cli.main([cmd], env, tg.url) == 2
    assert want in capsys.readouterr().err and tg.got == []


def test_unexpected_error_never_prints_details(monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError(f"https://api.telegram.org/bot{TOKEN}/getMe")
    monkeypatch.setattr(cli, "chat_id", boom)
    assert cli.main(["chat-id"], ENV) == 1
    assert "".join(capsys.readouterr()).strip() == "LỖI RuntimeError"


def test_error_does_not_carry_the_url_along():
    # Lỗi gốc của httpx giữ request, trong đó có URL kèm token.
    with pytest.raises(cli.CallError) as e:
        cli.chat_id(load_telegram(ENV).token, base_url="http://127.0.0.1:1", say=lambda _: None)
    assert str(e.value) == "CONNECT_FAILED"
    assert e.value.__cause__ is None and e.value.__suppress_context__
