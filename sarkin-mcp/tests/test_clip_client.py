"""Run from sarkin-mcp/: python -m unittest discover -s tests"""
from __future__ import annotations

import email
import unittest

import httpx

from sarkin_mcp.clip_client import ClipClient
from sarkin_mcp.config import Config

JPEG_BYTES = b"\xff\xd8\xff\xe0 stand-in image bytes \xff\xd9"


def _image_search_endpoint(request: httpx.Request) -> httpx.Response:
    """Stand-in for clip-api POST /v1/omeka/images/search.

    The route declares one required upload field, `image: UploadFile`.
    FastAPI answers 422 when the multipart body has no field with that name.
    """
    if request.method != "POST" or request.url.path != "/v1/omeka/images/search":
        return httpx.Response(404)
    header = b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n"
    message = email.message_from_bytes(header + request.content)
    uploads = {
        part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
        for part in message.walk()
        if part.get_filename()
    }
    if "image" not in uploads:
        return httpx.Response(422, json={"detail": [{"loc": ["body", "image"], "msg": "Field required"}]})
    return httpx.Response(200, json={"matches": [], "received_bytes": len(uploads["image"])})


class SearchByImageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.clip = ClipClient(Config())
        self.clip._client = httpx.Client(
            base_url=self.clip.base_url,
            transport=httpx.MockTransport(_image_search_endpoint),
        )

    def test_posts_the_bytes_in_the_image_field(self) -> None:
        result = self.clip.search_by_image(JPEG_BYTES, limit=6)
        self.assertEqual(result["received_bytes"], len(JPEG_BYTES))


if __name__ == "__main__":
    unittest.main()
