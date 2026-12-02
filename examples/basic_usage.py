import tkinter as tk
from tkinter import ttk

from audit_log import AuditLog


# Create and verify the audit log
with AuditLog("fitness_demo.db") as audit:
    audit.record_change(
        entity_type="Member",
        entity_id="101",
        actor="Admin",
        before={
            "name": "Riya Patel",
            "membership": "Monthly",
            "email": "riya@example.com",
        },
        after={
            "name": "Riya Shah",
            "membership": "Annual",
            "email": "riya.new@example.com",
        },
    )

    result = audit.verify()


# Create professional output window
root = tk.Tk()
root.title("Fitness High - Audit Log")
root.geometry("560x400")
root.configure(bg="#101827")
root.resizable(False, False)

# Header
header = tk.Frame(root, bg="#101827")
header.pack(fill="x", pady=(25, 10))

tk.Label(
    header,
    text="FITNESS HIGH",
    font=("Arial", 22, "bold"),
    fg="#38bdf8",
    bg="#101827",
).pack()

tk.Label(
    header,
    text="AUDIT LOG VERIFICATION SYSTEM",
    font=("Arial", 10),
    fg="#cbd5e1",
    bg="#101827",
).pack(pady=5)

# Result card
card = tk.Frame(root, bg="#1e293b")
card.pack(fill="x", padx=30, pady=15)

status_color = "#22c55e" if result.valid else "#ef4444"
status_text = (
    "VERIFICATION SUCCESSFUL"
    if result.valid
    else "VERIFICATION FAILED"
)

tk.Label(
    card,
    text="●  " + status_text,
    font=("Arial", 14, "bold"),
    fg=status_color,
    bg="#1e293b",
).pack(pady=(20, 15))

# Result details
details = [
    ("Audit Log Created", "Yes"),
    ("Chain Integrity", "Valid" if result.valid else "Invalid"),
    ("Events Checked", str(result.checked_events)),
]

for label_text, value_text in details:
    row = tk.Frame(card, bg="#1e293b")
    row.pack(fill="x", padx=25, pady=8)

    tk.Label(
        row,
        text=label_text,
        font=("Arial", 11),
        fg="#cbd5e1",
        bg="#1e293b",
    ).pack(side="left")

    tk.Label(
        row,
        text=value_text,
        font=("Arial", 11, "bold"),
        fg="white",
        bg="#1e293b",
    ).pack(side="right")

tk.Label(
    card,
    text="All audit events verified successfully."
    if result.valid
    else (result.reason or "Audit verification failed."),
    font=("Arial", 10),
    fg=status_color,
    bg="#1e293b",
    wraplength=450,
).pack(pady=(15, 20))

# Close button
tk.Button(
    root,
    text="Close",
    command=root.destroy,
    font=("Arial", 10, "bold"),
    bg="#38bdf8",
    fg="#101827",
    activebackground="#0ea5e9",
    relief="flat",
    padx=25,
    pady=8,
).pack(pady=10)

root.mainloop()

