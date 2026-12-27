"""Same-origin, visible course navigation. Authentication stays with the user."""
import re
from urllib.parse import urljoin, urlsplit


def school_page(url):
    try:
        loc = urlsplit(url)
        return (loc.scheme == "https" and loc.netloc.lower() in ("sis.cuhk.edu.cn", "sis.cuhk.edu.cn:443")
                and not loc.path.lower().startswith("/sso/"))
    except (TypeError, ValueError):
        return False


def allowed(page):
    if not school_page(page.url):
        return False
    targets = [f for f in page.frames if f.name == "TargetContent"]
    return len(targets) <= 1 and all(school_page(f.url) for f in targets)


def matches(base, href, component):
    if not isinstance(href, str) or not href or "\\" in href or not school_page(base):
        return False
    try:
        link = urlsplit(urljoin(base, href))
        return (link.scheme == "https" and link.netloc == urlsplit(base).netloc
                and bool(re.fullmatch(r"/psp/[a-zA-Z0-9_-]{1,40}/EMPLOYEE/HRMS/" +
                                      re.escape(component), link.path)))
    except ValueError:
        return False


_HOME = "s/WEBLIB_PTPP_SC.HOMEPAGE.FieldFormula.IScript_AppHP"
_MANAGE = re.compile(r"^(?:课程管理|Course Management)$", re.I)
_CATALOG = re.compile(r"^(?:课程目录|Course Catalog)$", re.I)


def _link(page, label, component):
    nodes = page.locator("a:visible").filter(has_text=label)
    if nodes.count() != 1 or not label.fullmatch(nodes.inner_text(timeout=4000).strip()):
        return False
    attrs = ("download", "onclick")
    if (nodes.get_attribute("target", timeout=4000) not in (None, "", "_self", "_parent")
            or any(nodes.get_attribute(k, timeout=4000) is not None for k in attrs)
            or not matches(page.url, nodes.get_attribute("href", timeout=4000), component)):
        return False
    nodes.click(timeout=8000)
    return True


def course_management(page):
    return allowed(page) and _link(page, _MANAGE, _HOME)


_BROWSE = re.compile(r"^(?:浏览(?:课程)?目录|Browse Course Catalog)$", re.I)
_BROWSE_COMPONENT = "c/ESTABLISH_COURSES.SSS_BROWSE_CATLG.GBL"


def open_catalog(page):
    """Follow the visible hierarchy once, checking each destination in order."""
    if not allowed(page):
        return False
    def visible(label):
        return page.locator("a:visible").filter(has_text=label)
    if not visible(_BROWSE).count():
        if not visible(_CATALOG).count():
            if not course_management(page) or not allowed(page):
                return False
            visible(_CATALOG).first.wait_for(state="visible", timeout=8000)
        if not _link(page, _CATALOG, _HOME) or not allowed(page):
            return False
        visible(_BROWSE).first.wait_for(state="visible", timeout=8000)
    if not _link(page, _BROWSE, _BROWSE_COMPONENT) or not allowed(page):
        return False
    page.locator('iframe[name="TargetContent"]:visible').first.wait_for(state="visible", timeout=8000)
    return allowed(page)
