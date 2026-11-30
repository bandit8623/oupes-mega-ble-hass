"""The two forms of the app's config-net-info frame (read out of Cleanergy 1.7.2).

`SingleBleDevice.getBleToDeviceSendConfigNetInfoCmd1` picks by whether it holds a claim token:

    token      -> opcode 0xA3, the token occupies the token slot, nothing follows
    no token   -> opcode 0xA8, ten zero bytes, then the user id (5 bytes, big endian)

This integration has always sent the token-less form. It authenticates - the station streams
telemetry - but it has never been accepted as a claim, which is why the token form exists here.
"""

import pathlib
import sys

_SRC = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "oupes_mega_ble" / "protocol.py"
_NS: dict = {}
exec(compile(_SRC.read_text(encoding="utf-8"), "protocol.py", "exec"), _NS)
body = _NS["build_config_net_body"]
field = _NS["_field"]

KEY = "bd236b1695"
OPEN_ID = "oZx8Yk3pQr7sT1uV5wX9yA2b"
UID = 24680
TOKEN = "Ab3dEf6hIj9kLm2nOp5qRs8tUv1wXy4z"[:30]


def test_token_form_uses_the_claim_opcode_and_carries_the_token():
    b = body(KEY, open_id=OPEN_ID, user_id=UID, token=TOKEN)
    assert b[0] == 0x01                      # frame prefix
    assert b[1] == 0xA3                      # claim opcode
    assert TOKEN.encode() in b
    # the app appends nothing after the token in this form
    assert not b.endswith(UID.to_bytes(5, "big"))


def test_token_form_ends_with_the_token():
    b = body(KEY, open_id=OPEN_ID, user_id=UID, token=TOKEN)
    assert b.endswith(TOKEN.encode())


def test_tokenless_form_keeps_the_auth_opcode_and_user_id():
    b = body(KEY, open_id=OPEN_ID, user_id=UID)
    assert b[1] == 0xA8                      # what has always been sent
    assert b.endswith(UID.to_bytes(5, "big"))


def test_tokenless_form_has_ten_zero_bytes_before_the_user_id():
    b = body(KEY, open_id=OPEN_ID, user_id=UID)
    tail = b[-15:-5]
    assert tail == bytes(10)


def test_empty_ssid_is_filled_with_0x01_bytes():
    b = body(KEY)
    # prefix, opcode, then the 32-byte ssid field
    assert b[2:34] == bytes([1]) * 32


def test_both_forms_share_the_prefix_and_ssid_layout():
    a = body(KEY, open_id=OPEN_ID, user_id=UID)
    b = body(KEY, open_id=OPEN_ID, user_id=UID, token=TOKEN)
    assert a[0] == b[0] == 0x01
    assert a[2:34] == b[2:34]


def test_key_and_open_id_fields_are_where_the_app_puts_them():
    b = body(KEY, open_id=OPEN_ID, user_id=UID)
    assert b[34 + 64 + 6 : 34 + 64 + 6 + 10] == field(KEY, 10)
    assert b[34 + 64 + 6 + 10 : 34 + 64 + 6 + 10 + 33] == field(OPEN_ID, 33)


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("  PASS  " + name)
            except AssertionError as exc:
                failed += 1
                print("  FAIL  " + name + chr(10) + "        " + str(exc))
    print("some tests failed" if failed else "all tests passed")
    sys.exit(1 if failed else 0)


def test_claim_token_looks_like_the_app_s():
    gen = _NS["generate_claim_token"]
    t = gen()
    assert len(t) == 30
    assert all(c.isalnum() and c.isascii() for c in t)
    assert gen() != gen()


def test_the_shipped_flag_is_off():
    """The token form must not change live behaviour until it is tested on a station."""
    src = (pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "oupes_mega_ble" / "ble_pairing.py").read_text(encoding="utf-8")
    assert "CLAIM_WITH_TOKEN = False" in src


def test_reconfigure_releases_the_ble_link_before_claiming():
    """The station serves one client; the coordinator must let go before a claim.

    Field evidence 2026-11-30: at the unit, the Bluetooth indicator was solid while a claim ran
    from the reconfigure dialog, i.e. Home Assistant itself held the link.
    """
    src = (pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "oupes_mega_ble" / "config_flow.py").read_text(encoding="utf-8")
    at = src.index("async def async_step_reconfigure_pairing")
    body = src[at:src.index("if not self._reconfigure_task.done()", at)]
    # unloading the entry stops the coordinator's continuous task; shutting the coordinator
    # down alone let it reconnect into the middle of the claim
    assert "config_entries.async_unload" in body
    assert body.index("async_unload") < body.index("async_pair_device(**kwargs)")


def test_a_failed_claim_reloads_the_entry():
    """The claim unloads the entry to free the radio; a failure must bring it back.

    Without this, a failed re-pair left the entry unloaded and Home Assistant blind to the
    station until the next restart (seen 2026-11-30 21:24).
    """
    src = (pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "oupes_mega_ble" / "config_flow.py").read_text(encoding="utf-8")
    at = src.index("async def async_step_reconfigure_pairing")
    body = src[at:src.index("async def async_step_reconfigure_save", at)]
    assert "async_reload(entry.entry_id)" in body


def test_app_framing_flags_the_final_chunk_and_drops_the_terminator():
    """BlePackage.reqCmdToPkg: last chunk carries index|0x80, and nothing follows it."""
    build = _NS["build_config_net_info"]
    frames = build(KEY, open_id=OPEN_ID, user_id=UID, token=TOKEN, app_framing=True)
    n = len(frames)
    assert [f[0] for f in frames] == [0x01] * n
    assert [f[1] for f in frames[:-1]] == list(range(n - 1))      # plain indexes
    assert frames[-1][1] == (n - 1) | 0x80                        # flagged last chunk
    assert frames[-1][1] != 0x89 or n == 10                       # 0x89 only if it is chunk 10
    assert all(len(f) == 20 for f in frames)


def test_shipped_framing_still_ends_with_the_terminator():
    build = _NS["build_config_net_info"]
    frames = build(KEY, open_id=OPEN_ID, user_id=UID)
    assert frames[-1][1] == 0x89
    assert frames[-1][2:19] == bytes(17)      # empty terminator; byte 19 is its CRC
