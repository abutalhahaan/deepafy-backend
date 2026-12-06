from django.db import migrations


def backfill_activity_publishers_and_actors(apps, schema_editor):
    db = schema_editor.connection.alias

    Activity = apps.get_model("activity", "Activity")
    ActivityLike = apps.get_model("activity", "ActivityLike")
    ActivityComment = apps.get_model("activity", "ActivityComment")
    ContentType = apps.get_model("contenttypes", "ContentType")

    personal_ct, _ = ContentType.objects.using(db).get_or_create(
        app_label="identity",
        model="personalaccount",
    )
    institution_ct, _ = ContentType.objects.using(db).get_or_create(
        app_label="institution",
        model="institutionprofile",
    )

    for activity in Activity.objects.using(db).all().iterator():
        if activity.publisher_content_type_id is None:
            if activity.personal_account_id:
                activity.publisher_content_type_id = personal_ct.pk
                activity.publisher_object_id = str(activity.personal_account_id)
                if activity.created_by_id is None:
                    activity.created_by_id = (
                        activity.personal_account.identity_id
                    )
            elif activity.institution_id:
                activity.publisher_content_type_id = institution_ct.pk
                activity.publisher_object_id = str(activity.institution_id)
                if activity.created_by_id is None:
                    activity.created_by_id = activity.institution.identity_id

            activity.save(
                using=db,
                update_fields=[
                    "publisher_content_type",
                    "publisher_object_id",
                    "created_by",
                ],
            )

    for like in ActivityLike.objects.using(db).all().iterator():
        if like.actor_content_type_id is None and like.personal_account_id:
            like.actor_content_type_id = personal_ct.pk
            like.actor_object_id = str(like.personal_account_id)
            if like.created_by_id is None:
                like.created_by_id = like.personal_account.identity_id

            like.save(
                using=db,
                update_fields=[
                    "actor_content_type",
                    "actor_object_id",
                    "created_by",
                ],
            )

    for comment in ActivityComment.objects.using(db).all().iterator():
        if comment.actor_content_type_id is None:
            if comment.personal_account_id:
                comment.actor_content_type_id = personal_ct.pk
                comment.actor_object_id = str(comment.personal_account_id)
                if comment.created_by_id is None:
                    comment.created_by_id = (
                        comment.personal_account.identity_id
                    )
            elif comment.institution_id:
                comment.actor_content_type_id = institution_ct.pk
                comment.actor_object_id = str(comment.institution_id)
                if comment.created_by_id is None:
                    comment.created_by_id = comment.institution.identity_id

            comment.save(
                using=db,
                update_fields=[
                    "actor_content_type",
                    "actor_object_id",
                    "created_by",
                ],
            )


class Migration(migrations.Migration):

    dependencies = [
        ("activity", "0011_remove_activitylike_unique_activity_like_and_more"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(
            backfill_activity_publishers_and_actors,
            migrations.RunPython.noop,
        ),
    ]
