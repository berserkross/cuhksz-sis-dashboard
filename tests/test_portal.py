"""Navigation may only follow exact, visible school course components."""
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock

from dashboard import portal


ORIGIN = "https://sis.cuhk.edu.cn"
PATH = "/psp/mock/EMPLOYEE/HRMS/"
COMPONENT = "c/ESTABLISH_COURSES.SSS_BROWSE_CATLG.GBL"


class PortalTests(unittest.TestCase):
    def test_catalog_relative_paths_and_frames(self):
        base = ORIGIN + PATH + "h/"
        href = PATH + COMPONENT
        self.assertTrue(portal.matches(base, href + "?Folder=one", COMPONENT))
        self.assertTrue(portal.matches(base, "../" + COMPONENT, COMPONENT))
        for bad in (None, "", href + "/other", href.replace("CATLG", "CATL"),
                    href.replace("HRMS", "UNKNOWN"), "//other.invalid" + href,
                    "http://sis.cuhk.edu.cn" + href, "javascript:void(0)", "\\\\other.invalid" + href):
            self.assertFalse(portal.matches(base, bad, COMPONENT))
        frame = SimpleNamespace(name="TargetContent", url=ORIGIN + href)
        self.assertFalse(portal.allowed(SimpleNamespace(url=base, frames=[frame, frame])))

    def test_unexpected_activation_stops_before_click(self):
        page = MagicMock(url=ORIGIN + PATH + "h/", frames=[])
        link = page.locator.return_value.filter.return_value
        link.count.return_value = 1
        link.inner_text.return_value = "浏览目录"
        good = {"href": PATH + COMPONENT}
        for attrs in ({"download": ""}, {"target": "_blank"}, {"onclick": "other()"},
                      {"href": "https://other.invalid" + PATH + COMPONENT}):
            link.get_attribute.side_effect = lambda k, **_: (good | attrs).get(k)
            self.assertFalse(portal._link(page, portal._BROWSE, COMPONENT))
        link.get_attribute.side_effect = lambda k, **_: good.get(k)
        link.count.return_value = 2
        self.assertFalse(portal._link(page, portal._BROWSE, COMPONENT))
        link.count.return_value = 1
        link.inner_text.return_value = "浏览目录 / 申请"
        self.assertFalse(portal._link(page, portal._BROWSE, COMPONENT))
        link.click.assert_not_called()
        link.inner_text.return_value = "Browse Course Catalog"
        self.assertTrue(portal._link(page, portal._BROWSE, COMPONENT))
        link.click.assert_called_once()
