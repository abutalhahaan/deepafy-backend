"""Central account-to-account Follow and Connection operations."""

from django.db import IntegrityError, transaction
from django.db.models import Q

from .account_context import (
    AccountContextError,
    resolve_account_for_identity,
)
from .models import Connection, Follow, UserIdentity, PersonalAccount


SUPPORTED_TARGET_TYPES = {"personal", "professional", "institution"}


def resolve_relationship_target(username, account_type):
    """Resolve a public username and explicit account type."""
    account_type = str(account_type or "").strip().lower()

    if account_type not in SUPPORTED_TARGET_TYPES:
        raise AccountContextError("Unsupported target account type.")

    if account_type in {"personal", "professional"}:
        personal_account = (
            PersonalAccount.objects
            .select_related("identity")
            .filter(
                username=username,
                is_active=True,
                identity__is_active=True,
            )
            .first()
        )

        if personal_account is None:
            raise AccountContextError("Target account was not found.")

        return resolve_account_for_identity(
            personal_account.identity,
            "personal",
        )

    identity = UserIdentity.objects.filter(
        username=username,
        is_active=True,
    ).first()

    if identity is None:
        raise AccountContextError("Target account was not found.")

    return resolve_account_for_identity(identity, "institution")


def _ref_filter(prefix, account):
    return {
        f"{prefix}_account_content_type": account["content_type"],
        f"{prefix}_account_object_id": account["object_id"],
    }


def _validate_distinct_accounts(source, target):
    if source["identity"].pk == target["identity"].pk:
        raise AccountContextError(
            "Accounts belonging to the same identity cannot interact."
        )


# -------------------------
# Follow
# -------------------------

def create_follow(source, target):
    _validate_distinct_accounts(source, target)

    lookup = {
        **_ref_filter("follower", source),
        **_ref_filter("following", target),
    }

    try:
        with transaction.atomic():
            follow, created = Follow.objects.get_or_create(
                **lookup,
                defaults={
                    "follower": source["identity"],
                    "following": target["identity"],
                },
            )
    except IntegrityError:
        follow = Follow.objects.get(**lookup)
        created = False

    return follow, created


def remove_follow(source, target):
    lookup = {
        **_ref_filter("follower", source),
        **_ref_filter("following", target),
    }
    deleted, _ = Follow.objects.filter(**lookup).delete()
    return deleted > 0


def is_following(source, target):
    return Follow.objects.filter(
        **_ref_filter("follower", source),
        **_ref_filter("following", target),
    ).exists()


def follow_counts(account):
    return {
        "followers_count": Follow.objects.filter(
            **_ref_filter("following", account)
        ).count(),
        "following_count": Follow.objects.filter(
            **_ref_filter("follower", account)
        ).count(),
    }



def followers_for(account):
    return (
        Follow.objects.filter(**_ref_filter("following", account))
        .select_related("follower")
        .prefetch_related("follower_account")
        .order_by("-created_at")
    )




def following_for(account):
    return (
        Follow.objects.filter(**_ref_filter("follower", account))
        .select_related("following")
        .prefetch_related("following_account")
        .order_by("-created_at")
    )



# -------------------------
# Connection
# -------------------------

def _connection_between(sender, receiver, lock=False):
    queryset = Connection.objects
    if lock:
        queryset = queryset.select_for_update()

    return queryset.filter(
        **_ref_filter("sender", sender),
        **_ref_filter("receiver", receiver),
    ).first()


def create_connection_request(sender, receiver):
    _validate_distinct_accounts(sender, receiver)

    with transaction.atomic():
        existing = _connection_between(sender, receiver, lock=True)
        if existing is not None:
            return existing, False, existing.status

        reverse = _connection_between(receiver, sender, lock=True)
        if reverse is not None:
            if reverse.status == Connection.Status.PENDING:
                return reverse, False, "pending_received"
            if reverse.status == Connection.Status.ACCEPTED:
                return reverse, False, Connection.Status.ACCEPTED
            if reverse.status == Connection.Status.BLOCKED:
                return reverse, False, Connection.Status.BLOCKED

        try:
            with transaction.atomic():
                connection = Connection.objects.create(
                    sender=sender["identity"],
                    receiver=receiver["identity"],
                    sender_account_content_type=sender["content_type"],
                    sender_account_object_id=sender["object_id"],
                    receiver_account_content_type=receiver["content_type"],
                    receiver_account_object_id=receiver["object_id"],
                    status=Connection.Status.PENDING,
                )
        except IntegrityError:
            existing = _connection_between(sender, receiver)
            if existing is not None:
                return existing, False, existing.status

            reverse = _connection_between(receiver, sender)
            if reverse is not None:
                return reverse, False, reverse.status
            raise

        return connection, True, Connection.Status.PENDING


def connection_status(viewer, target):
    if viewer["identity"].pk == target["identity"].pk:
        return {"status": "self", "connection_id": None}

    outgoing = _connection_between(viewer, target)
    if outgoing is not None:
        status = {
            Connection.Status.PENDING: "pending_sent",
            Connection.Status.ACCEPTED: "connected",
        }.get(outgoing.status, outgoing.status)
        return {"status": status, "connection_id": outgoing.pk}

    incoming = _connection_between(target, viewer)
    if incoming is not None:
        status = {
            Connection.Status.PENDING: "pending_received",
            Connection.Status.ACCEPTED: "connected",
        }.get(incoming.status, incoming.status)
        return {"status": status, "connection_id": incoming.pk}

    return {"status": "none", "connection_id": None}


def transition_connection_request(actor, connection_id, action):
    """Apply accept, decline or cancel with account-level ownership checks."""
    if action not in {"accept", "decline", "cancel"}:
        raise AccountContextError("Unsupported connection action.")

    with transaction.atomic():
        connection = Connection.objects.select_for_update().filter(
            pk=connection_id
        ).first()

        if connection is None:
            raise AccountContextError("Connection request not found.")

        if action == "cancel":
            expected = _ref_filter("sender", actor)
            if not all(
                getattr(connection, key) == value
                for key, value in expected.items()
            ):
                raise PermissionError("You cannot cancel this request.")

            if connection.status != Connection.Status.PENDING:
                raise ValueError("Only pending requests can be cancelled.")

            connection.delete()
            return None, "cancelled"

        expected = _ref_filter("receiver", actor)
        if not all(
            getattr(connection, key) == value
            for key, value in expected.items()
        ):
            raise PermissionError(
                "You are not allowed to update this request."
            )

        if action == "accept":
            if connection.status == Connection.Status.ACCEPTED:
                return connection, Connection.Status.ACCEPTED
            if connection.status != Connection.Status.PENDING:
                raise ValueError("Only pending requests can be accepted.")
            connection.status = Connection.Status.ACCEPTED

        elif action == "decline":
            if connection.status == Connection.Status.DECLINED:
                return connection, Connection.Status.DECLINED
            if connection.status != Connection.Status.PENDING:
                raise ValueError("Only pending requests can be declined.")
            connection.status = Connection.Status.DECLINED

        connection.save(update_fields=["status", "updated_at"])
        return connection, connection.status



def connections_for(account):
    outgoing = _ref_filter("sender", account)
    incoming = _ref_filter("receiver", account)

    def optimized(queryset):
        return (
            queryset.select_related("sender", "receiver")
            .prefetch_related("sender_account", "receiver_account")
            .order_by("-created_at")
        )

    return {
        "connections": optimized(
            Connection.objects.filter(
                status=Connection.Status.ACCEPTED
            ).filter(Q(**outgoing) | Q(**incoming))
        ),
        "received_requests": optimized(
            Connection.objects.filter(
                status=Connection.Status.PENDING,
                **incoming,
            )
        ),
        "sent_requests": optimized(
            Connection.objects.filter(
                status=Connection.Status.PENDING,
                **outgoing,
            )
        ),
    }

