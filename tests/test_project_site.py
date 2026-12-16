"""检查项目主页在 GitHub Pages 子路径下的资源和下载入口。"""
from html.parser import HTMLParser
from pathlib import Path
import re


DOCS = Path(__file__).resolve().parents[1] / "docs"


class SiteLinks(HTMLParser):
    """提取页面内的锚点、资源和链接。"""

    def __init__(self):
        super().__init__()
        self.ids = set()
        self.urls = []
        self.feed((DOCS / "index.html").read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == "id":
                assert value not in self.ids
                self.ids.add(value)
            elif key in ("src", "href"):
                self.urls.append(value)


def test_project_site_paths():
    """按实际文件名比较，避免 Windows 忽略大小写导致线上图片失效。"""
    page = SiteLinks()
    files = {path.relative_to(DOCS).as_posix() for path in DOCS.rglob("*") if path.is_file()}
    css = (DOCS / "site.css").read_text(encoding="utf-8")
    for url in page.urls + re.findall(r'url\(["\']?([^"\')]+)', css):
        if url.startswith("#"):
            assert url[1:] in page.ids
        elif not url.startswith("https://"):
            assert url in files


def test_downloads_match_readme():
    """检查两个公开安装包与项目首页一致，避免链接指向本地调试版。"""
    readme = (DOCS.parent / "README.md").read_text(encoding="utf-8")
    downloads = [url for url in SiteLinks().urls if "/releases/download/" in url]
    assert sorted(Path(url).suffix for url in downloads) == [".apk", ".zip"]
    for url in downloads:
        assert url in readme
