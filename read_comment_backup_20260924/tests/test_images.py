from xhs_corpus import images as images_mod
from xhs_corpus.images import _ext, download_images


def test_ext():
    assert _ext("https://cdn/x/1.webp?x-oss=1") == "webp"
    assert _ext("https://cdn/x/1.PNG") == "png"
    assert _ext("https://cdn/x/1.jpeg") == "jpg"  # jpeg 归一为 jpg
    assert _ext("https://cdn/x/noext") == "jpg"


def test_download_images_names_and_idempotent(tmp_path, monkeypatch):
    calls = []

    def fake_fetch(url, path, ua, timeout=20.0):
        calls.append(path.name)
        path.write_bytes(b"fake-" + path.name.encode())
        return True

    monkeypatch.setattr(images_mod, "_fetch", fake_fetch)
    urls = [
        "https://cdn/1.jpg",
        "https://cdn/2.png",
        "https://cdn/1.jpg",  # 重复 URL 去重,只下 2 张
    ]
    saved = download_images("note1", urls, tmp_path, user_agent="ua")
    names = sorted(p.name for p in (tmp_path / "note1").iterdir())
    assert names == ["01.jpg", "02.png"]
    assert len(calls) == 2
    assert saved == [str(tmp_path / "note1" / "01.jpg"), str(tmp_path / "note1" / "02.png")]

    # 幂等:文件已存在则不再发请求
    saved2 = download_images("note1", urls, tmp_path, user_agent="ua")
    assert len(calls) == 2
    assert saved2 == saved


def test_download_images_tolerates_failure(tmp_path, monkeypatch):
    def always_fail(url, path, ua, timeout=20.0):
        return False

    monkeypatch.setattr(images_mod, "_fetch", always_fail)
    monkeypatch.setattr(images_mod.time, "sleep", lambda s: None)  # 跳过重试退避
    saved = download_images("note2", ["https://cdn/a.jpg"], tmp_path)
    assert saved == []
    assert not (tmp_path / "note2" / "01.jpg").exists()  # 半截文件不残留
