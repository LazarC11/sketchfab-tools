"""All sidebar pages, in sidebar order.

To add a new tool:
1. Copy ui/pages/_template.py to ui/pages/my_tool.py and fill in build().
2. Import it below and add the class to PAGES.
3. Commit, tag a new version (git tag v1.3.0 && git push --tags). GitHub builds the
   exe and the app offers the update.
"""

from ui.pages.accounts import AccountsPage
from ui.pages.addons import AddonsPage
from ui.pages.drafts import DraftsPage
from ui.pages.masks import MasksPage
from ui.pages.models import ModelsPage
from ui.pages.photos import PhotosPage
from ui.pages.settings import SettingsPage
from ui.pages.transfers import TransfersPage
from ui.pages.upload import UploadPage

PAGES = [
    ModelsPage,
    UploadPage,
    TransfersPage,
    DraftsPage,
    PhotosPage,
    MasksPage,
    AccountsPage,
    AddonsPage,     # this one and Settings are pinned to the bottom of the sidebar
    SettingsPage,
]
