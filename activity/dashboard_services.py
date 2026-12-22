import calendar
from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.db.models import Count, Q
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from activity.models import Activity, ActivityLike, ActivityComment


ALLOWED_PERIODS = {"all", "7d", "30d", "90d", "6m", "1y"}


def engagement_period_start(period, now):
    if period == "all":
        return None

    if period in {"7d", "30d", "90d"}:
        days = {"7d": 7, "30d": 30, "90d": 90}[period]
        return now - timedelta(days=days)

    months = {"6m": 6, "1y": 12}[period]
    month_index = now.month - 1 - months
    year = now.year + month_index // 12
    month = month_index % 12 + 1
    day = min(now.day, calendar.monthrange(year, month)[1])

    return now.replace(year=year, month=month, day=day)


def get_account_engagement_summary(account, period="all"):
    """
    Engagement statistics for an account's original published posts.
    Interactions are filtered by interaction timestamp, not post creation.
    """
    if period not in ALLOWED_PERIODS:
        raise ValueError("Invalid engagement period.")

    now = timezone.now()
    start_at = engagement_period_start(period, now)

    content_type = ContentType.objects.get_for_model(
        account,
        for_concrete_model=False,
    )

    posts = Activity.objects.filter(
        publisher_content_type=content_type,
        publisher_object_id=str(account.pk),
        is_published=True,
        shared_from__isnull=True,
    )

    like_filter = Q()
    comment_filter = Q()
    share_filter = Q(shares__is_published=True)

    if start_at is not None:
        like_filter &= Q(
            likes__created_at__gte=start_at,
            likes__created_at__lte=now,
        )
        comment_filter &= Q(
            comments__created_at__gte=start_at,
            comments__created_at__lte=now,
        )
        share_filter &= Q(
            shares__created_at__gte=start_at,
            shares__created_at__lte=now,
        )

    rows = list(
        posts.annotate(
            likes_total=Count("likes", filter=like_filter, distinct=True),
            comments_total=Count(
                "comments",
                filter=comment_filter,
                distinct=True,
            ),
            shares_total=Count(
                "shares",
                filter=share_filter,
                distinct=True,
            ),
        ).values(
            "id",
            "content",
            "created_at",
            "likes_total",
            "comments_total",
            "shares_total",
        )
    )

    def serialize(row):
        return {
            "id": row["id"],
            "content": (row["content"] or "").strip(),
            "created_at": (
                row["created_at"].isoformat()
                if row["created_at"] else None
            ),
            "like_count": row["likes_total"],
            "comment_count": row["comments_total"],
            "share_count": row["shares_total"],
        }

    post_ids = [row["id"] for row in rows]

    if period in {"7d", "30d", "90d"}:
        truncation = TruncDate("created_at")
        granularity = "day"
    else:
        truncation = TruncMonth("created_at")
        granularity = "month"

    trend = {}

    def add_trend(queryset, key):
        grouped = (
            queryset
            .annotate(bucket=truncation)
            .values("bucket")
            .annotate(total=Count("id"))
            .order_by("bucket")
        )

        for item in grouped:
            bucket = item["bucket"]
            if bucket is None:
                continue

            label = bucket.isoformat()
            trend.setdefault(
                label,
                {
                    "period": label,
                    "likes": 0,
                    "comments": 0,
                    "shares": 0,
                },
            )
            trend[label][key] = item["total"]

    if post_ids:
        likes_query = ActivityLike.objects.filter(
            activity_id__in=post_ids,
        )
        comments_query = ActivityComment.objects.filter(
            activity_id__in=post_ids,
        )
        shares_query = Activity.objects.filter(
            shared_from_id__in=post_ids,
            is_published=True,
        )

        if start_at is not None:
            likes_query = likes_query.filter(
                created_at__gte=start_at,
                created_at__lte=now,
            )
            comments_query = comments_query.filter(
                created_at__gte=start_at,
                created_at__lte=now,
            )
            shares_query = shares_query.filter(
                created_at__gte=start_at,
                created_at__lte=now,
            )

        add_trend(likes_query, "likes")
        add_trend(comments_query, "comments")
        add_trend(shares_query, "shares")

    totals = {
        "likes": sum(row["likes_total"] for row in rows),
        "comments": sum(row["comments_total"] for row in rows),
        "shares": sum(row["shares_total"] for row in rows),
    }

    def ranked(key):
        return [
            serialize(row)
            for row in sorted(
                rows,
                key=lambda item: (item[key], item["created_at"]),
                reverse=True,
            )[:10]
        ]

    return {
        "period": period,
        "trend_granularity": granularity,
        "totals": totals,
        "breakdown": totals,
        "trend": sorted(
            trend.values(),
            key=lambda item: item["period"],
        ),
        "most_liked": ranked("likes_total"),
        "most_commented": ranked("comments_total"),
        "most_shared": ranked("shares_total"),
    }
