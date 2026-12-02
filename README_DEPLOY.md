# FitnessHigh Gym Management

## Features
- Administrator password gate
- Add members
- Update member names and active/inactive status
- Remove members with a confirmation checkbox
- Search and view members
- Member totals and active/inactive counts
- Responsive Streamlit layout for phone, tablet, and desktop

## 1. Local setup

Install dependencies:

```bash
pip install -r requirements.txt
```

Create a `.env` file in the same folder as `gym_editor.py`:

```env
SUPABASE_URL=https://YOUR-PROJECT.supabase.co
SUPABASE_KEY=YOUR_SUPABASE_PUBLISHABLE_OR_ANON_KEY
ADMIN_PASSWORD=choose-a-long-private-password
```

Use the Supabase publishable/anon key only. Never put a `service_role` or secret key in this app.

Run:

```bash
streamlit run gym_editor.py
```

## 2. Publish a shareable website

1. Create a private GitHub repository and upload `gym_editor.py` and `requirements.txt`.
2. Do not upload `.env`.
3. In Streamlit Community Cloud, create a new app and connect the repository.
4. Set the main file path to `gym_editor.py`.
5. In the app's Settings / Secrets area, add:

```toml
SUPABASE_URL = "https://YOUR-PROJECT.supabase.co"
SUPABASE_KEY = "YOUR_SUPABASE_PUBLISHABLE_OR_ANON_KEY"
ADMIN_PASSWORD = "choose-a-long-private-password"
```

6. Deploy. Streamlit will provide a website URL that can be opened on phones, tablets, and computers.
7. Share the website URL with your teacher. Share the admin password separately only if your teacher is meant to edit records.

## Security notes

- Do not commit `.env`, passwords, or Supabase secret/service-role keys to GitHub.
- The app password is a basic application gate, not a substitute for Supabase user authentication and per-user authorization.
- The SQL policies previously configured for `anon` allow anyone holding the project's anon key to read and change the table. Before using real member data or publishing this app, replace those broad policies with authenticated-user policies and implement proper Supabase Auth/authorization. Do not store real member information until access is secured.
- If this is only a teacher demo, use dummy member data.
