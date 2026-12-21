"""The independent book document is public shell content, not a private-data route."""
from fastapi.testclient import TestClient

from backend.xueya.app import create_app
from backend.xueya.config import Config


def test_book_document_and_assets_are_served_without_exposing_private_files(tmp_path):
    app = create_app(Config(data_dir=tmp_path / 'data'), start_jobs=False)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        response = client.get('/book.html?courseId=course-data-structures')
        assert response.status_code == 200
        assert response.headers['content-type'].startswith('text/html')
        assert response.headers['cache-control'] == 'no-cache'
        assert 'id="bookContent"' in response.text
        assert 'js/book-page.js' in response.text
        assert 'js/app.js' not in response.text
        assert 'id="spacePage"' not in response.text
        for html in (client.get('/').text, response.text):
            assert html.index('js/course-books.js') < html.index('js/course-center.js')
            assert 'css/course-books.css' in html
        for path, media_type in [('/js/book-page.js', 'text/javascript'),
                                 ('/js/course-books.js', 'text/javascript'),
                                 ('/css/course-books.css', 'text/css'),
                                 ('/assets/earth-night.jpg', 'image/jpeg'),
                                 ('/css/book-page.css', 'text/css')]:
            asset = client.get(path)
            assert asset.status_code == 200
            assert asset.headers['content-type'].startswith(media_type)
            refreshed = client.get(path, headers={'If-None-Match': asset.headers['etag']})
            assert refreshed.status_code == 304 and refreshed.content == b''
        for course in ('operating-system', 'database', 'machine-learning', 'ai-agent'):
            illustration = client.get(f'/assets/cover-{course}.svg')
            assert illustration.status_code == 200
            assert illustration.headers['content-type'].startswith('image/svg+xml')
        for path in ('/.env', '/.tmp/delivery/db/workspace.sqlite', '/private-book.html'):
            assert client.get(path).status_code == 404
