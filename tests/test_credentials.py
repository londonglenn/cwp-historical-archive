import sys
from unittest.mock import Mock

import pytest

from cwp import credentials


def test_token(monkeypatch):
    monkeypatch.setenv("CWP_BOT_TOKEN", "environment")
    monkeypatch.setattr(credentials, "getpass", lambda _: "replacement")
    assert credentials.get_token(1) == "environment"
    assert credentials.get_token(1, True) == "replacement"
    api = Mock()
    monkeypatch.setitem(sys.modules, "win32cred", api)
    monkeypatch.setitem(sys.modules, "pywintypes", Mock(error=OSError))
    credentials.credential(1, "save", "fictional")
    assert api.CredWrite.call_args.args[0]["CredentialBlob"] == "fictional"
    api.CredRead.return_value = {"CredentialBlob": "fictional".encode("utf-16-le")}
    assert credentials.credential(1, "read") == "fictional"
    api.CredRead.return_value = {"CredentialBlob": "fictional"}
    assert credentials.credential(1, "read") == "fictional"
    credentials.credential(1, "forget")
    assert api.CredDelete.call_args.args[0] == api.CredRead.call_args.args[0]
    error = OSError()
    error.winerror = 1168
    api.CredRead.side_effect = error
    assert credentials.credential(1, "read") is None
    error.winerror = 5
    with pytest.raises(SystemExit):
        credentials.credential(1, "read")
