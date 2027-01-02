from unittest import TestCase
from unittest.mock import patch


class DashboardCase(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.enterClassContext(patch("dotenv.load_dotenv"))
        cls.enterClassContext(patch("core.app_settings.st.secrets", {}))
        cls.enterClassContext(patch.dict("os.environ", dict.fromkeys(
            ("TMDB_API_KEY", "PROFILE_DATABASE_URL", "NEON_AUTH_URL", "APP_ORIGIN", "PERFORMANCE_LOG"), ""
        )))
