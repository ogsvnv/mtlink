import hashlib

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.advisors.models import AdvisorScript
from apps.advisors.parsers import AdvisorJSONParser
from apps.advisors.serializers import (
    MAX_USER_ADVISOR_SCRIPTS,
    MAX_USER_ADVISOR_STORAGE,
    AdvisorScriptCreateSerializer,
    AdvisorScriptSerializer,
)


User = get_user_model()


class AdvisorLibraryView(APIView):
    parser_classes = [AdvisorJSONParser]

    def get(self, request):
        scripts = AdvisorScript.objects.filter(user=request.user)
        return Response(
            {"results": AdvisorScriptSerializer(scripts, many=True).data}
        )

    def post(self, request):
        serializer = AdvisorScriptCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        code = serializer.validated_data["code"]
        size_bytes = len(code.encode("utf-8"))
        digest = hashlib.sha256(code.encode("utf-8")).hexdigest()

        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            script = AdvisorScript.objects.filter(
                user=user,
                sha256=digest,
            ).first()
            if script is not None:
                return Response(AdvisorScriptSerializer(script).data)

            usage = AdvisorScript.objects.filter(user=user).aggregate(
                script_count=Count("pk"),
                total_size=Sum("size_bytes"),
            )
            if usage["script_count"] >= MAX_USER_ADVISOR_SCRIPTS:
                raise serializers.ValidationError(
                    {
                        "detail": (
                            "Достигнут лимит количества советников в библиотеке "
                            f"({MAX_USER_ADVISOR_SCRIPTS})."
                        )
                    }
                )

            total_size = usage["total_size"] or 0
            if total_size + size_bytes > MAX_USER_ADVISOR_STORAGE:
                raise serializers.ValidationError(
                    {
                        "detail": (
                            "Достигнут лимит объёма библиотеки советников "
                            f"({MAX_USER_ADVISOR_STORAGE // (1024 * 1024)} МиБ)."
                        )
                    }
                )

            script = AdvisorScript.objects.create(
                user=user,
                name=serializer.validated_data["name"],
                version=serializer.validated_data["version"],
                code=code,
                sha256=digest,
                size_bytes=size_bytes,
            )

        return Response(
            AdvisorScriptSerializer(script).data,
            status=status.HTTP_201_CREATED,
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
