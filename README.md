[README.md](https://github.com/user-attachments/files/30388183/README.md)
# EventFlow

A smart event management and ticketing platform built with FastAPI. EventFlow lets organizers create events, share a registration link, and manage attendees with QR-code-based check-in — all from one dashboard.

## Features

- **Organizer authentication** — secure signup/login with hashed passwords and JWT-based sessions
- **Event creation** — set title, description, date & time, capacity, and venue
- **Shareable registration links** — attendees register with just their name and phone number
- **Instant QR tickets** — every registration generates a unique QR code ticket automatically
- **Live attendance dashboard** — track total registered, checked-in, paid, unpaid, and remaining spots in real time
- **QR check-in scanning** — scan attendee tickets at the entry gate for instant check-in
- **Manual attendee management** — add attendees manually, mark payments as paid, search and filter the attendee list
- **Event lifecycle controls** — edit, close registration, cancel, or reuse an existing event
- **CSV export** — export the full attendee list for audits or record-keeping

## Screenshots

### Landing Page
![Landing Page](screenshots/eventflow_landingpage.png)

### Organizer Dashboard
![Dashboard](screenshots/eventflow_dashboard.png)

### Create Event
![Create Event](screenshots/eventflow_create.png)

### Attendee Registration
![Register](screenshots/eventflow_register.png)

### Instant QR Ticket
![Ticket](screenshots/eventflow_ticket.png)

### QR Scanning at Entry
![Scan QR](screenshots/eventflow_scan.png)

### Attendance & Admin Management
![Admin Dashboard](screenshots/eventflow_admin_dashboard.png)

## Tech Stack

- **Backend:** FastAPI, SQLAlchemy, SQLite
- **Auth:** JWT (python-jose), bcrypt password hashing
- **Frontend:** Jinja2 templates, HTML/CSS
- **QR Codes:** qrcode + Pillow

## Project Structure

```
event_ticketing_project/
├── main.py              # App entry point, route registration
├── auth.py              # Authentication & JWT handling
├── database.py           # DB engine and session setup
├── models.py             # SQLAlchemy models
├── routers/
│   ├── organizer.py       # Signup/login routes
│   ├── events.py          # Event CRUD, registration, attendance
│   └── tickets.py         # QR ticket generation & scanning
├── templates/             # Jinja2 HTML templates
├── static/                # CSS assets
└── requirements.txt
```

## Setup & Installation

1. **Clone the repository**
   ```bash
   git clone https://github.com/chandan-2025/event-ticketing-project.git
   cd event-ticketing-project
   ```

2. **Create and activate a virtual environment**
   ```bash
   python -m venv venv
   # Windows
   .\venv\Scripts\activate
   # macOS/Linux
   source venv/bin/activate
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Set up environment variables**

   Create a `.env` file in the project root:
   ```
   SECRET_KEY=your-random-secret-key-here
   ```
   Generate a secure key with:
   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

5. **Run the app**
   ```bash
   uvicorn main:app --reload
   ```

6. Open your browser at `http://127.0.0.1:8000`

## How It Works

**Organizer flow:** Sign up → log in → create an event from the dashboard → copy the registration link and share it → track live registrations, check-ins, and payments from the attendance page → export attendee data as CSV when needed.

**Attendee flow:** Open the shared registration link → fill in name and phone number → instantly receive a QR code ticket → show the QR code at the entry gate to be checked in.

## Roadmap

- [ ] Email/SMS ticket delivery
- [ ] Payment gateway integration
- [ ] Multi-organizer team accounts
- [ ] Analytics dashboard for past events

## License

This project is for personal/portfolio use.
