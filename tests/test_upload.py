import io
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import pandas as pd
from dashboard_case import DashboardCase
from streamlit.testing.v1 import AppTest

from core.diary_data import add_known_metadata, normalize_diary, read_export
from core.movie_metadata import MetadataError, fetch_movie_metadata

HEADER = 'Name,Year,Rating,Watched Date\n'


class Upload(io.BytesIO):
    name = 'letterboxd.zip'

    def __init__(self, diary):
        buffer = io.BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('diary.csv', diary)
        super().__init__(buffer.getvalue())


class DiaryTests(DashboardCase):
    def test_list_named_diary_does_not_conflict_with_export(self):
        from core.export_profile import read_profile

        upload = Upload((HEADER + "NULL,2020,4,2025-01-01\n").encode())
        with ZipFile(upload, "a") as archive:
            archive.writestr("lists/diary.csv", "Name,Year\nAnother film,2020\n")
            archive.writestr("watchlist.csv", "Name,Year\n007,1995\n")
        content = upload.getvalue()
        diary = read_export(content, upload.name)
        profile = read_profile(content, upload.name, diary)
        self.assertEqual(profile["watched"][0]["title"], "NULL")
        self.assertEqual(profile["watchlist"][0]["title"], "007")

    def test_export_limits(self):
        from core.export_profile import read_profile

        def profile(repeats, watchlist):
            upload = Upload((HEADER + "Film,2020,4,2024-01-01\n" * repeats).encode())
            with ZipFile(upload, "a") as archive:
                archive.writestr("watchlist.csv", "Name,Year\n" + watchlist)
            data = upload.getvalue()
            return read_profile(data, upload.name, read_export(data, upload.name))

        with patch("core.diary_data.MAX_ROWS", 4), patch("core.export_profile.MAX_FILMS", 2):
            self.assertEqual(len(profile(2, "Film,2020\nFilm,2021\n")["watched"]), 1)
            with self.assertRaisesRegex(ValueError, "distinct films"):
                profile(1, "Film,2021\nFilm,2022\n")
            with self.assertRaisesRegex(ValueError, "rows"):
                profile(4, "Film,2020\n")
            with self.assertRaisesRegex(ValueError, "rows"):
                profile(5, "")


    def setUp(self):
        self.enterContext(patch("ui.recommendation_ui.tmdb_get", return_value={"results": []}))
        environment = patch.dict('os.environ', {'TMDB_API_KEY':'test-key'})
        environment.start()
        self.addCleanup(environment.stop)

    def test_original_export_ignores_deleted_diaries(self):
        buffer = io.BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('diary.csv', HEADER + 'Arrival,2016,5,2026-12-01\nArrival,2016,4,2026-12-02\n')
            archive.writestr('deleted/diary.csv', 'not a diary')
            archive.writestr('orphaned/diary.csv', 'not a diary')
        frame = read_export(buffer.getvalue(), 'letterboxd.zip')
        self.assertEqual(len(frame), 2)
        self.assertEqual(frame.iloc[0]['Rating'], 4)

    def test_invalid_uploads(self):
        for content, name in [(b'bad zip', 'export.zip'), (b'', 'diary.csv'), (b'Name,Rating\nTest,5\n', 'ratings.csv'), (HEADER.encode(), 'diary.csv')]:
            with self.subTest(name=name, content=content), self.assertRaises(ValueError):
                read_export(content, name)

    def test_no_diary_in_zip(self):
        buffer = io.BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('deleted/diary.csv', HEADER)
        with self.assertRaisesRegex(ValueError, 'one diary.csv'):
            read_export(buffer.getvalue(), 'export.zip')

    def test_unrated_and_invalid_dates(self):
        frame = read_export((HEADER + 'Arrival,2016,,bad-date\nAlien,1979,7,2026-12-01\n').encode(), 'diary.csv')
        self.assertEqual(len(frame), 2)
        self.assertTrue(frame['Rating'].isna().all())
        self.assertEqual(frame['Watched Date'].isna().sum(), 1)

    def test_metadata_does_not_copy_example_ratings(self):
        frame = read_export((HEADER + 'Arrival,2016,2,2026-12-01\nArrival,2016,3,2026-12-02\n').encode(), 'diary.csv')
        example = normalize_diary(pd.DataFrame([{'Name':'Arrival','Year':2016,'Rating':5,'Watched Date':'2020-01-01','Runtime':116,'Genres':'Drama','Poster_URL':'https://image.tmdb.org/t/p/w500/a.jpg'}]))
        result = add_known_metadata(frame, example)
        self.assertEqual(result['Rating'].tolist(), [3, 2])
        self.assertEqual(result['Runtime'].tolist(), [116, 116])
        self.assertEqual(example['Rating'].tolist(), [5])

    def test_app_landing_example_and_independent_session(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'dashboard.py')).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.metric), 0)
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.metric), 0)
        self.assertIn('enter a saved Letterboxd username', app.info[0].value)
        next(button for button in app.button if button.label == "Try Atazeon’s example").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[1].value, '3.66 / 5')
        self.assertFalse(any(b.label == "Diary" for b in app.button))
        next(b for b in app.button if b.label == "View diary entries").click().run()
        self.assertIn("All time · 81 viewings", [h.value for h in app.caption])
        other = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'dashboard.py')).run()
        self.assertEqual(len(other.metric), 0)

    def test_uploaded_new_movie_gets_metadata(self):
        upload = Upload((HEADER + 'Arrival,2016,5,2026-12-01\nArrival,2016,4,2026-12-02\n').encode())
        details = {'Runtime':116, 'Genres':'Drama, Science Fiction', 'Poster_URL':'https://image.tmdb.org/t/p/w500/a.jpg', 'TMDB_Rating':8, 'Language':'en'}
        with patch('streamlit.file_uploader', return_value=upload), patch('core.movie_metadata.fetch_movie_metadata', return_value=details) as fetch:
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'dashboard.py')).run(timeout=20)
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.metric[0].value, '2')
            self.assertEqual(app.metric[1].value, '4.00 / 5')
            self.assertEqual(app.metric[3].value, '3.9')
            self.assertEqual(fetch.call_count, 1)
            app.run()
            self.assertEqual(fetch.call_count, 1)

    def test_diary_automatically_loads_past_100_movies(self):
        rows = "".join(f"Unique film {i},2000,4,2026-01-01\n" for i in range(110))
        upload = Upload((HEADER + rows).encode())
        with patch("streamlit.file_uploader", return_value=upload), patch(
            "core.movie_metadata.fetch_movie_metadata", return_value={"Runtime": 60}
        ) as fetch:
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py")).run()
            app.button[0].click().run(timeout=20)
            self.assertFalse(app.exception)
            self.assertEqual(app.metric[3].value, "110.0")
            self.assertEqual(fetch.call_count, 110)

    def test_api_failure_keeps_diary(self):
        upload = Upload((HEADER + 'Unknown film,2026,5,2026-12-01\n').encode())
        with patch('streamlit.file_uploader', return_value=upload), patch('core.movie_metadata.fetch_movie_metadata', side_effect=MetadataError('TMDB unavailable')):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'dashboard.py')).run(timeout=20)
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.metric[0].value, '1')
            self.assertTrue(app.warning)

    def test_app_rejects_standalone_diary(self):
        upload = io.BytesIO((HEADER + 'Arrival,2016,5,2026-12-01\n').encode())
        upload.name = 'diary.csv'
        with patch('streamlit.file_uploader', return_value=upload):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'dashboard.py')).run()
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertIn('Upload the ZIP', app.error[0].value)
            self.assertFalse(app.metric)

    def test_invalid_upload_shows_error(self):
        with patch('streamlit.file_uploader', return_value=Upload(b'Not,a,diary\n1,2,3\n')):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'dashboard.py')).run()
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.error)
            self.assertFalse(app.metric)

    def test_missing_key_keeps_upload_usable(self):
        upload = Upload((HEADER + 'New movie,2026,,2026-12-01\n').encode())
        with patch.dict('os.environ', {'TMDB_API_KEY':''}), patch('streamlit.file_uploader', return_value=upload):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'dashboard.py')).run()
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.metric[0].value, '1')
            self.assertEqual(app.metric[1].value, 'Not rated')
            self.assertTrue(app.warning)

    def test_zip_uncompressed_size_limit(self):
        buffer = io.BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('diary.csv', HEADER + 'Arrival,2016,5,2026-12-01\n')
        with patch('core.diary_data.MAX_BYTES', len(HEADER)):
            with self.assertRaises(ValueError):
                read_export(buffer.getvalue(), 'export.zip')

    def test_tmdb_does_not_fall_back_to_wrong_film(self):
        response = unittest.mock.Mock(status_code=200)
        response.json.return_value = {'results':[{'title':'Different film','release_date':'2016-01-01','id':1}]}
        with patch('core.movie_metadata.requests.Session.get', return_value=response) as get:
            self.assertEqual(fetch_movie_metadata('Arrival', 2016, 'test-key'), {})
            self.assertEqual(get.call_count, 2)

    def test_api_key_not_in_errors(self):
        response = unittest.mock.Mock(status_code=401)
        with patch('core.movie_metadata.requests.Session.get', return_value=response), self.assertRaises(MetadataError) as error:
            fetch_movie_metadata('Arrival', 2016, 'private-test-key')
        self.assertNotIn('private-test-key', str(error.exception))


if __name__ == '__main__':
    unittest.main()
