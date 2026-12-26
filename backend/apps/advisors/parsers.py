from io import BytesIO

from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser


MAX_ADVISOR_REQUEST_SIZE = 1024 * 1024


class AdvisorJSONParser(JSONParser):
    """Parse advisor uploads with a bounded request-body read."""

    def parse(self, stream, media_type=None, parser_context=None):
        parser_context = parser_context or {}
        request = parser_context.get("request")
        meta = getattr(request, "META", {})
        content_length = meta.get("CONTENT_LENGTH")

        if content_length:
            try:
                content_length = int(content_length)
            except (TypeError, ValueError):
                raise ParseError("Некорректный размер запроса.") from None

            if content_length > MAX_ADVISOR_REQUEST_SIZE:
                raise ParseError(
                    "Размер JSON-запроса не должен превышать 1 МиБ."
                )

        body = stream.read(MAX_ADVISOR_REQUEST_SIZE + 1)
        if len(body) > MAX_ADVISOR_REQUEST_SIZE:
            raise ParseError("Размер JSON-запроса не должен превышать 1 МиБ.")

        return super().parse(
            BytesIO(body),
            media_type=media_type,
            parser_context=parser_context,
        )
