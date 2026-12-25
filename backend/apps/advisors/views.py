import hashlib
from pathlib import Path

from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.advisors.models import AdvisorFile
from apps.advisors.serializers import (
    AdvisorFileSerializer,
    AdvisorFileUploadSerializer,
)


class AdvisorFileListCreateView(APIView):
    parser_classes = (MultiPartParser, FormParser)

    def get(self, request):
        files = AdvisorFile.objects.filter(user=request.user)
        return Response(
            {"results": AdvisorFileSerializer(files, many=True).data}
        )

    def post(self, request):
        serializer = AdvisorFileUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        uploaded_file = serializer.validated_data["file"]
        digest = hashlib.sha256()
        for chunk in uploaded_file.chunks():
            digest.update(chunk)
        uploaded_file.seek(0)

        advisor_file = AdvisorFile.objects.filter(
            user=request.user,
            sha256=digest.hexdigest(),
        ).first()
        if advisor_file is not None:
            return Response(
                AdvisorFileSerializer(advisor_file).data,
                status=status.HTTP_200_OK,
            )

        name = serializer.validated_data.get("name", "").strip()
        if not name:
            name = Path(uploaded_file.name).stem[:120]

        advisor_file = AdvisorFile.objects.create(
            user=request.user,
            name=name,
            file=uploaded_file,
            sha256=digest.hexdigest(),
            size_bytes=uploaded_file.size,
        )
        return Response(
            AdvisorFileSerializer(advisor_file).data,
            status=status.HTTP_201_CREATED,
        )
