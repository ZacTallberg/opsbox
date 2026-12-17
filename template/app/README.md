# __APP__

__ABOUT__

Started from the opsbox app template: a small Django app that is born shippable.

## Run it locally

    python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
    DEBUG=1 python manage.py migrate && DEBUG=1 python manage.py runserver

## Ship it

On the box, from a checkout of this repository:

    opsbox-app-deploy          # the first time: creates the dokku app, its name, storage and secrets, then ships
    ship __APP__               # every time after

## Signing in

The app has no sign-in of its own. To arrive signed in as the operator from the console, run once on
the box:

    opsbox-sso __APP__

then open `https://__OPS_HOST__/studio/console/sso/__APP__`. The pass is signed with a key only the
console and this app hold, lasts two minutes and works once. Wrap a view in `operator_required`
(`app/views.py`) to send anyone who is not signed in through that door.
