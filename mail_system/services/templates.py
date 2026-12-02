from django.template import Context, Engine


def render_email_template(template_source, context=None, autoescape=True):
    engine = Engine(autoescape=autoescape)
    template = engine.from_string(template_source or "")
    return template.render(Context(context or {}))


def render_mail_template(mail_template, context=None):
    if not mail_template.is_active:
        raise ValueError("Email template is inactive.")

    context = context or {}

    return {
        "subject": render_email_template(
            mail_template.subject,
            context,
            autoescape=False,
        ),
        "text_body": render_email_template(
            mail_template.text_body,
            context,
            autoescape=False,
        ),
        "html_body": render_email_template(
            mail_template.html_body,
            context,
            autoescape=True,
        ),
    }
