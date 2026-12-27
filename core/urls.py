from .views import user_language_preference, user_font_preference
from django.urls import path

from .views import central_popup_settings, feature_access_controls, update_feature_access, start_feature_trial, check_feature_access, premium_packages, premium_status, activate_premium, payment_methods, create_payment_transaction, review_payment_transaction, personal_font_styles, personal_font_favorites, editor_image_upload, messaging_appearance, messaging_appearance_update, messaging_appearance_image_update, dmail_inbox, dmail_mailbox_move, dmail_mailbox_list, dmail_send, dmail_reply, dmail_thread, dmail_sent, dmail_draft_save, dmail_draft_list, dmail_draft_update, dmail_draft_delete, dmail_draft_send, message_conversations, message_send, message_conversation_detail, message_send, calendar_list, calendar_favorites, animation_registry_list, animation_user_settings, animation_user_preferences_update, animation_admin_settings, animation_admin_account_settings

from .views import messaging_attachment_file

from .views import dmail_recipient_search

urlpatterns = [
    path(
        "messaging/attachments/<int:attachment_id>/file/",
        messaging_attachment_file,
        name="messaging-attachment-file",
    ),

    path("language/preference/", user_language_preference, name="user-language-preference"),
    path("font/preference/", user_font_preference, name="user-font-preference"),
    path("messages/conversations/", message_conversations, name="message-conversations"),
    path("messages/send/", message_send, name="message-send"),
    path("messages/conversations/<int:conversation_id>/", message_conversation_detail, name="message-conversation-detail"),
    path("messages/send/", message_send, name="message-send"),
    path("messaging/inbox/", dmail_inbox, name="dmail-inbox"),
    path("messaging/mailbox/", dmail_mailbox_list, name="dmail-mailbox-list"),
    path("messaging/<int:message_id>/mailbox/", dmail_mailbox_move, name="dmail-mailbox-move"),
    path("messaging/send/", dmail_send, name="dmail-send"),
    path("messaging/recipient-search/", dmail_recipient_search, name="dmail-recipient-search"),
    path("messaging/<int:message_id>/reply/", dmail_reply, name="dmail-reply"),
    path("messaging/<int:message_id>/thread/", dmail_thread, name="dmail-thread"),
    path("messaging/sent/", dmail_sent, name="dmail-sent"),
    path("messaging/draft/save/", dmail_draft_save, name="dmail-draft-save"),
    path("messaging/draft/", dmail_draft_list, name="dmail-draft-list"),
    path("messaging/draft/<int:draft_id>/", dmail_draft_update, name="dmail-draft-update"),
    path("messaging/draft/<int:draft_id>/delete/", dmail_draft_delete, name="dmail-draft-delete"),
    path("messaging/draft/<int:draft_id>/send/", dmail_draft_send, name="dmail-draft-send"),

    path("animation/registry/", animation_registry_list, name="animation-registry-list"),
    path("animation/settings/", animation_user_settings, name="animation-user-settings"),
    path("animation/preferences/", animation_user_preferences_update, name="animation-user-preferences-update"),
    path("admin/animation/settings/", animation_admin_settings, name="animation-admin-settings"),
    path("admin/animation/account-settings/", animation_admin_account_settings, name="animation-admin-account-settings"),
    path("popup-settings/", central_popup_settings, name="central-popup-settings"),
    path("calendars/", calendar_list, name="calendar-list"),
    path("calendars/favorites/", calendar_favorites, name="calendar-favorites"),
    path("personal-font-styles/", personal_font_styles, name="personal-font-styles"),
    path("personal-accounts/<int:personal_account_id>/font-favorites/", personal_font_favorites, name="personal-font-favorites"),
    path("editor-image-upload/", editor_image_upload, name="editor-image-upload"),
    path("messaging/appearance/", messaging_appearance, name="messaging-appearance"),
    path("messaging/appearance/update/", messaging_appearance_update, name="messaging-appearance-update"),
    path("messaging/appearance/image/", messaging_appearance_image_update, name="messaging-appearance-image-update"),
    path("premium-status/", premium_status, name="premium-status"),
    path("premium-activate/", activate_premium, name="premium-activate"),
    path("premium-packages/", premium_packages, name="premium-packages"),
    path("payment-methods/", payment_methods, name="payment-methods"),
    path("payment-transactions/", create_payment_transaction, name="create-payment-transaction"),
    path("admin/payment-transactions/<int:transaction_id>/review/", review_payment_transaction, name="review-payment-transaction"),
    path("feature-access/", feature_access_controls, name="feature-access-controls"),
    path("feature-access/<str:feature_key>/trial/", start_feature_trial, name="start-feature-trial"),
    path("feature-access/<str:feature_key>/check/", check_feature_access, name="check-feature-access"),
    path("admin/feature-access/<str:feature_key>/<str:account_type>/", update_feature_access, name="admin-update-feature-access"),
]


from .views import dmail_file_download

urlpatterns += [
    path(
        "dmail-files/<int:attachment_id>/",
        dmail_file_download,
        name="dmail-file-download",
    ),
]
