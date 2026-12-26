import hashlib

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Count, Sum
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.pagination import CursorPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.advisors.authentication import StrategyRunnerAuthentication
from apps.advisors.lifecycle import (
    AdvisorRunStateConflict,
    InvalidAdvisorRunHeartbeat,
    StaleAdvisorRunLease,
    claim_next_advisor_run,
    record_advisor_run_heartbeat,
    restart_advisor_run,
    start_advisor_run,
    stop_advisor_run,
)
from apps.advisors.models import AdvisorInstance, AdvisorLog, AdvisorRun, AdvisorScript
from apps.advisors.run_serializers import (
    AdvisorRunClaimRequestSerializer,
    AdvisorRunClaimSerializer,
    AdvisorRunCreateSerializer,
    AdvisorRunHeartbeatSerializer,
    AdvisorRunSerializer,
    AdvisorRunSupervisorStateSerializer,
    AdvisorLogFilterSerializer,
)
from apps.advisors.parsers import AdvisorJSONParser
from apps.market.services import get_market_data_feed
from apps.advisors.serializers import (
    MAX_USER_ADVISOR_SCRIPTS,
    MAX_USER_ADVISOR_STORAGE,
    AdvisorInstanceCreateSerializer,
    AdvisorInstanceSerializer,
    AdvisorInstanceUpdateSerializer,
    AdvisorScriptCreateSerializer,
    AdvisorScriptSerializer,
)


User = get_user_model()
MAX_USER_ADVISOR_INSTANCES = 100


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
                parameter_schema=serializer.validated_data["parameter_schema"],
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
        try:
            script.delete()
        except ProtectedError:
            return Response(
                {
                    "detail": (
                        "Нельзя удалить версию, пока существуют её экземпляры. "
                        "Сначала удалите или переназначьте экземпляры."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdvisorInstanceListView(APIView):
    parser_classes = [AdvisorJSONParser]

    def get(self, request):
        instances = (
            AdvisorInstance.objects
            .filter(user=request.user)
            .select_related("advisor_script")
        )
        return Response(
            {"results": AdvisorInstanceSerializer(instances, many=True).data}
        )

    def post(self, request):
        serializer = AdvisorInstanceCreateSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        values = dict(serializer.validated_data)
        script = values.pop("advisor_script")

        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            script = get_object_or_404(
                AdvisorScript.objects.select_for_update(),
                pk=script.pk,
                user=user,
            )
            if AdvisorInstance.objects.filter(user=user).count() >= (
                MAX_USER_ADVISOR_INSTANCES
            ):
                raise serializers.ValidationError(
                    {
                        "detail": (
                            "Достигнут лимит количества экземпляров советников "
                            f"({MAX_USER_ADVISOR_INSTANCES})."
                        )
                    }
                )
            instance = AdvisorInstance.objects.create(
                user=user,
                advisor_script=script,
                **values,
            )

        return Response(
            AdvisorInstanceSerializer(instance).data,
            status=status.HTTP_201_CREATED,
        )


class AdvisorInstanceDetailView(APIView):
    parser_classes = [AdvisorJSONParser]

    def get_instance(self, request, instance_id):
        return get_object_or_404(
            AdvisorInstance.objects.select_related("advisor_script"),
            pk=instance_id,
            user=request.user,
        )

    def get(self, request, instance_id):
        instance = self.get_instance(request, instance_id)
        return Response(AdvisorInstanceSerializer(instance).data)

    def patch(self, request, instance_id):
        instance = self.get_instance(request, instance_id)
        serializer = AdvisorInstanceUpdateSerializer(
            instance,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        instance.refresh_from_db()
        return Response(AdvisorInstanceSerializer(instance).data)

    def delete(self, request, instance_id):
        instance = self.get_instance(request, instance_id)
        try:
            instance.delete()
        except ProtectedError:
            return Response(
                {
                    "detail": (
                        "Нельзя удалить экземпляр, пока существуют его запуски. "
                        "Сначала удалите историю запусков."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


MAX_USER_ADVISOR_RUNS = 100


class AdvisorRunListCreateView(APIView):
    parser_classes = [AdvisorJSONParser]

    def get(self, request):
        runs = (
            AdvisorRun.objects
            .filter(user=request.user)
            .select_related(
                "advisor_instance__advisor_script",
                "account",
                "instrument",
                "feed",
            )
        )
        return Response(
            {"results": AdvisorRunSerializer(runs, many=True).data}
        )

    def post(self, request):
        serializer = AdvisorRunCreateSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data

        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            if AdvisorRun.objects.filter(user=user).count() >= (
                MAX_USER_ADVISOR_RUNS
            ):
                raise serializers.ValidationError(
                    {
                        "detail": (
                            "Достигнут лимит количества запусков советников "
                            f"({MAX_USER_ADVISOR_RUNS})."
                        )
                    }
                )

            try:
                instance = AdvisorInstance.objects.select_for_update().get(
                    pk=values["advisor_instance"].pk,
                    user=user,
                )
            except AdvisorInstance.DoesNotExist:
                return Response(
                    {"detail": "Экземпляр советника больше не существует."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            account = values["account"]
            instrument = values["instrument"]
            if AdvisorRun.objects.filter(
                user=user,
                advisor_instance=instance,
                status=AdvisorRun.Status.FAILED,
                last_error_code__in=("heartbeat_timeout", "stop_unconfirmed"),
            ).exists():
                return Response(
                    {
                        "detail": (
                            "У этого экземпляра есть запуск с неподтверждённой "
                            "остановкой. Сначала требуется сверка Supervisor."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            feed = get_market_data_feed(account)
            run = AdvisorRun.objects.create(
                user=user,
                advisor_instance=instance,
                account=account,
                instrument=instrument,
                feed=feed,
                name=values["name"],
                timeframe=values["timeframe"],
                parameters=dict(instance.parameters),
            )

        run = (
            AdvisorRun.objects
            .select_related(
                "advisor_instance__advisor_script",
                "account",
                "instrument",
                "feed",
            )
            .get(pk=run.pk)
        )
        return Response(
            AdvisorRunSerializer(run).data,
            status=status.HTTP_201_CREATED,
        )


class AdvisorRunDetailView(APIView):
    def get_run(self, request, run_id):
        return get_object_or_404(
            AdvisorRun.objects.select_related(
                "advisor_instance__advisor_script",
                "account",
                "instrument",
                "feed",
            ),
            pk=run_id,
            user=request.user,
        )

    def get(self, request, run_id):
        return Response(AdvisorRunSerializer(self.get_run(request, run_id)).data)

    def delete(self, request, run_id):
        with transaction.atomic():
            run = get_object_or_404(
                AdvisorRun.objects.select_for_update(),
                pk=run_id,
                user=request.user,
            )
            if (
                run.status == AdvisorRun.Status.FAILED
                and run.last_error_code in ("heartbeat_timeout", "stop_unconfirmed")
            ):
                return Response(
                    {
                        "detail": (
                            "Нельзя удалить запуск с неподтверждённой остановкой "
                            "до сверки Supervisor."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            if run.status not in (
                AdvisorRun.Status.CREATED,
                AdvisorRun.Status.STOPPED,
                AdvisorRun.Status.FAILED,
            ):
                return Response(
                    {"detail": "Сначала остановите запуск."},
                    status=status.HTTP_409_CONFLICT,
                )
            run.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdvisorRunLifecycleView(APIView):
    actions = {
        "start": start_advisor_run,
        "stop": stop_advisor_run,
        "restart": restart_advisor_run,
    }

    def post(self, request, run_id, action):
        operation = self.actions.get(action)
        if operation is None:
            return Response(
                {"detail": "Неизвестная операция управления запуском."},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            if action == "stop":
                run = operation(run_id, request.user)
            else:
                run = operation(
                    run_id,
                    request.user,
                    confirm_live_trading=(
                        request.data.get("confirm_live_trading") is True
                    ),
                )
        except AdvisorRun.DoesNotExist:
            return Response(
                {"detail": "Запуск не найден."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except IntegrityError:
            return Response(
                {
                    "detail": (
                        "Для этого экземпляра, счёта, инструмента и таймфрейма "
                        "уже существует активный запуск."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )
        except AdvisorRunStateConflict as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_409_CONFLICT,
            )

        run = (
            AdvisorRun.objects
            .select_related(
                "advisor_instance__advisor_script",
                "account",
                "instrument",
                "feed",
            )
            .get(pk=run.pk)
        )
        response_status = (
            status.HTTP_202_ACCEPTED
            if run.status in (
                AdvisorRun.Status.QUEUED,
                AdvisorRun.Status.STOPPING,
            )
            else status.HTTP_200_OK
        )
        return Response(
            AdvisorRunSerializer(run).data,
            status=response_status,
        )


class AdvisorRunClaimView(APIView):
    authentication_classes = (StrategyRunnerAuthentication,)
    permission_classes = (IsAuthenticated,)
    parser_classes = [AdvisorJSONParser]

    def post(self, request):
        serializer = AdvisorRunClaimRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run = claim_next_advisor_run(serializer.validated_data["worker_id"])
        if run is None:
            return Response(status=status.HTTP_204_NO_CONTENT)

        return Response(AdvisorRunClaimSerializer(run).data)


class AdvisorRunHeartbeatView(APIView):
    authentication_classes = (StrategyRunnerAuthentication,)
    permission_classes = (IsAuthenticated,)
    parser_classes = [AdvisorJSONParser]

    def post(self, request, run_id):
        serializer = AdvisorRunHeartbeatSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data

        try:
            run = record_advisor_run_heartbeat(
                run_id=run_id,
                worker_id=values["worker_id"],
                generation=values["generation"],
                worker_state=values["status"],
                error_code=values["error_code"],
                error_message=values["error_message"],
            )
        except StaleAdvisorRunLease:
            return Response(
                {"detail": "Run lease is stale. The worker must stop this run."},
                status=status.HTTP_409_CONFLICT,
            )
        except InvalidAdvisorRunHeartbeat as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(AdvisorRunSupervisorStateSerializer(run).data)


class AdvisorLogSerializer(serializers.ModelSerializer):
    advisor_instance_id = serializers.UUIDField(read_only=True, allow_null=True)
    run_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = AdvisorLog
        fields = (
            "id",
            "advisor_instance_id",
            "advisor_name",
            "run_id",
            "run_name",
            "symbol",
            "timeframe",
            "generation",
            "level",
            "message",
            "created_at",
        )
        read_only_fields = fields


class AdvisorLogCursorPagination(CursorPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = ("-created_at", "-id")


class AdvisorLogListView(APIView):
    def get(self, request):
        filters = AdvisorLogFilterSerializer(data=request.query_params)
        filters.is_valid(raise_exception=True)
        values = filters.validated_data

        queryset = AdvisorLog.objects.filter(user=request.user)
        if "level" in values:
            queryset = queryset.filter(level=values["level"])
        if "advisor_instance_id" in values:
            queryset = queryset.filter(
                advisor_instance_id=values["advisor_instance_id"]
            )

        paginator = AdvisorLogCursorPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(
            AdvisorLogSerializer(page, many=True).data
        )
