import hashlib

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.advisors.models import AdvisorScript
from apps.advisors.serializers import (
    AdvisorScriptCreateSerializer,
    AdvisorScriptSerializer,
)


class AdvisorLibraryView(APIView):
    def get(self, request):
        scripts = AdvisorScript.objects.filter(user=request.user)
        return Response(
            {"results": AdvisorScriptSerializer(scripts, many=True).data}
        )

    def post(self, request):
        serializer = AdvisorScriptCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        code = serializer.validated_data["code"]
        digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
        script, created = AdvisorScript.objects.get_or_create(
            user=request.user,
            sha256=digest,
            defaults={
                "name": serializer.validated_data["name"],
                "version": serializer.validated_data["version"],
                "code": code,
                "size_bytes": len(code.encode("utf-8")),
            },
        )
        return Response(
            AdvisorScriptSerializer(script).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class AdvisorLibraryDetailView(APIView):
    def delete(self, request, advisor_id):
        script = get_object_or_404(
            AdvisorScript,
            pk=advisor_id,
            user=request.user,
        )
        script.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
