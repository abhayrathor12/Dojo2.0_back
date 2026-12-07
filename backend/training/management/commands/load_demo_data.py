"""Load (or remove) demo content and users.

    python manage.py load_demo_data          # content for empty trainings + demo users with history
    python manage.py load_demo_data --clear  # remove everything this command created

Demo users use the @demo.local domain, password Demo@1234.
"""
import io
from datetime import timedelta
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from accounts.models import User
from training import review, services
from training.models import (
    MaterialCompletion, ModuleProgress, Option, Question, TestAttempt, TrainingMaterial, TrainingModule,
)

DEMO_DOMAIN = "@demo.local"
DEMO_PASSWORD = "Demo@1234"
DEMO_PREFIX = "demo-"
VIDEO = Path(__file__).resolve().parents[2] / "demo_assets" / "sample_video.mp4"
DEMO_VIDEO_LINK = "https://www.youtube.com/watch?v=aqz-KE-bpKQ"  # Big Buck Bunny (Blender Foundation, CC-BY)

CONTENT = {
    "L1": ("Workplace Safety Handbook", "Basic Machine Operation", "Shop-floor Safety Walkthrough", [
        ("What must you wear before operating a machine?", ["Sandals", "Safety shoes and gloves", "Nothing special", "A cap"], 1),
        ("Who do you report a safety issue to first?", ["Your supervisor", "Nobody", "A customer"], 0),
        ("When should the emergency stop be used?", ["At lunch time", "At the end of every shift", "When there is danger"], 2),
    ]),
    "L2": ("Standard Operating Procedures", "Machine Setup Guide", "Changeover in Practice", [
        ("What is an SOP?", ["A standard way of doing a task", "A safety shoe", "A type of machine"], 0),
        ("Before a changeover you should…", ["Skip the checklist", "Isolate power and follow the checklist", "Ask a customer"], 1),
        ("Who updates an SOP when a process changes?", ["Anyone, any time", "Nobody", "The process owner after approval"], 2),
    ]),
    "L3": ("Root Cause Analysis", "5 Why and Fishbone", "Solving a Real Line Stoppage", [
        ("The '5 Why' method is used to…", ["Find the root cause", "Count parts", "Plan holidays"], 0),
        ("A fishbone diagram groups causes by…", ["Colour", "Categories such as man, machine, method, material", "Date"], 1),
        ("After fixing a problem you should…", ["Forget about it", "Blame someone", "Verify the fix and standardise it"], 2),
    ]),
    "L4": ("Leading a Shift Team", "Coaching and Feedback", "Running a Daily Huddle", [
        ("A good daily huddle is…", ["Short, focused and regular", "Two hours long", "Optional for the leader"], 0),
        ("Effective feedback is…", ["Vague and late", "Specific and timely", "Only negative"], 1),
        ("When a team member makes a mistake, a leader should…", ["Shout", "Ignore it", "Coach them and fix the process"], 2),
    ]),
    "ADVANCE_DOJO": ("Advance Dojo Trainer Guide", "Standard Work and Skill Matrix", "Dojo Practice Session", [
        ("In the dojo, a new skill is first practised…", ["Directly on the live line", "In a safe practice area before the line", "Only by reading"], 1),
        ("An L4 dojo trainer should…", ["Demonstrate, observe and give feedback", "Only give lectures", "Let trainees learn alone"], 0),
        ("Standard work practised in the dojo makes sure…", ["Breaks are longer", "Fewer people are needed", "Every operator does the task the same safe way"], 2),
    ]),
    "QUALITY": ("Quality Standards Manual", "Inspection Checklist", "Spotting Defects", [
        ("If you find a defective part you should…", ["Ship it anyway", "Quarantine it and report it", "Hide it"], 1),
        ("Quality is the responsibility of…", ["Everyone", "Only the inspector", "Only the customer"], 0),
        ("A first-piece inspection is done…", ["Never", "At year end", "At the start of a run or after setup"], 2),
    ]),
    "HR": ("Code of Conduct", "Leave and Attendance Policy", "Welcome to the Company", [
        ("Harassment at work should be…", ["Ignored", "Reported to HR", "Joked about"], 1),
        ("To apply for planned leave you should…", ["Inform in advance through the leave process", "Just not come", "Tell a friend"], 0),
        ("Company information can be shared…", ["With anyone", "On social media", "Only with authorised people"], 2),
    ]),
    "EXTERNAL": ("Partner Course Notes", "Certification Guide", "Partner Training Session", [
        ("External training certificates should be…", ["Thrown away", "Submitted to HR for records", "Kept secret"], 1),
        ("Learnings from external training should be…", ["Shared with the team", "Forgotten", "Kept private"], 0),
        ("External training is delivered by…", ["Your family", "Customers", "Approved partner organisations"], 2),
    ]),
}

# Image materials (title, boxes of the diagram) added after the PDFs.
IMAGES = {
    "ADVANCE_DOJO": [
        ("Dojo Workstation Layout", ["Material in", "Setup", "Assembly", "Inspection", "Dispatch"]),
        ("Advanced Problem-Solving Cycle", ["Plan", "Do", "Check", "Act"]),
    ],
}

EMPLOYEES = [
    # first, last, script of (module, outcome, days_ago); outcome: pass / fail / pending / partial
    ("Vikram", "Joshi", [("L1", "pass", 70), ("L2", "pass", 49), ("L3", "pass", 30), ("QUALITY", "pass", 28), ("L4", "pass", 9)]),
    ("Karan", "Singh", [("L1", "pass", 63), ("L2", "fail", 45), ("L2", "pass", 40), ("L3", "pass", 16), ("HR", "pass", 12)]),
    ("Priya", "Nair", [("L1", "pass", 56), ("QUALITY", "pass", 35), ("L2", "pass", 20), ("L3", "pending", 1)]),
    ("Meena", "Sharma", [("L1", "pass", 42), ("L2", "pass", 13), ("EXTERNAL", "pending", 2)]),
    ("Arjun", "Patil", [("L1", "fail", 33), ("L1", "pass", 27), ("QUALITY", "fail", 6)]),
    ("Sana", "Khan", [("L1", "pass", 21), ("HR", "pass", 8), ("L2", "partial", 0)]),
    ("Ravi", "Kumar", [("L1", "pending", 0)]),
    ("Anita", "Desai", [("L1", "partial", 0)]),
    ("Rahul", "Verma", [("L1", "fail", 4)]),
    ("Neha", "Gupta", []),
]


def make_pdf(title, subtitle):
    try:
        big, small = ImageFont.truetype("arial.ttf", 44), ImageFont.truetype("arial.ttf", 28)
    except OSError:
        big = small = ImageFont.load_default()
    pages = []
    for n in range(1, 4):
        im = Image.new("RGB", (1240, 1754), "white")
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 1240, 170], fill=(79, 70, 229))
        d.text((60, 45), title, fill="white", font=big)
        d.text((60, 110), subtitle, fill=(224, 231, 255), font=small)
        d.text((60, 240), f"Section {n}", fill=(15, 23, 42), font=big)
        for i in range(16):
            d.text((60, 340 + i * 72), f"{n}.{i + 1}  Demo training content for {title.lower()}.", fill=(71, 85, 105), font=small)
        d.text((540, 1680), f"Page {n} of 3", fill=(148, 163, 184), font=small)
        pages.append(im)
    buf = io.BytesIO()
    pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:])
    return buf.getvalue()


def make_image(title, subtitle, steps):
    """A simple PNG flow diagram: a title bar and numbered boxes joined by arrows."""
    try:
        big, small = ImageFont.truetype("arial.ttf", 46), ImageFont.truetype("arial.ttf", 28)
    except OSError:
        big = small = ImageFont.load_default()
    w, h = 1600, 900
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w, 150], fill=(29, 78, 216))
    d.text((60, 35), title, fill="white", font=big)
    d.text((60, 95), subtitle, fill=(219, 234, 254), font=small)
    n, gap = len(steps), 50
    bw = (w - 120 - gap * (n - 1)) // n
    top, bh = 380, 200
    for i, step in enumerate(steps):
        x = 60 + i * (bw + gap)
        d.rounded_rectangle([x, top, x + bw, top + bh], radius=24, fill=(239, 246, 255), outline=(29, 78, 216), width=4)
        d.ellipse([x + bw // 2 - 28, top - 28, x + bw // 2 + 28, top + 28], fill=(245, 158, 11))
        d.text((x + bw // 2, top), str(i + 1), fill="white", font=small, anchor="mm")
        d.text((x + bw // 2, top + bh // 2), step, fill=(15, 23, 42), font=small, anchor="mm")
        if i < n - 1:
            ax = x + bw + 6
            d.line([ax, top + bh // 2, ax + gap - 14, top + bh // 2], fill=(100, 116, 139), width=5)
            d.polygon([(ax + gap - 12, top + bh // 2 - 12), (ax + gap - 2, top + bh // 2), (ax + gap - 12, top + bh // 2 + 12)], fill=(100, 116, 139))
    d.text((w // 2, h - 60), "Demo training image", fill=(148, 163, 184), font=small, anchor="mm")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class Command(BaseCommand):
    help = "Load demo training content and demo users (or remove them with --clear)."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Remove demo users and demo content.")
        parser.add_argument("--content-only", action="store_true", help="Only load training content, no users.")

    def handle(self, *args, **opts):
        if opts["clear"]:
            return self.clear()
        with transaction.atomic():
            self.load_content()
            if not opts["content_only"]:
                self.load_users()
        self.stdout.write(self.style.SUCCESS("Demo data ready."))

    # ------------------------------------------------------------------
    def load_content(self):
        for code, (pdf1, pdf2, video, questions) in CONTENT.items():
            module = TrainingModule.objects.get(code=code)
            if module.materials.exists() or module.questions.exists():
                self.stdout.write(f"  {module.title}: has content already - skipped")
                continue
            for n, title in enumerate((pdf1, pdf2), 1):
                data = make_pdf(title, module.title)
                name = f"{DEMO_PREFIX}pdf{n}.pdf"
                m = TrainingMaterial(module=module, kind="PDF", order=n, title=title, original_name=name, size=len(data))
                m.file.save(name, ContentFile(data), save=True)
            order = 3
            for n, (title, steps) in enumerate(IMAGES.get(code, []), 1):
                data = make_image(title, module.title, steps)
                name = f"{DEMO_PREFIX}image{n}.png"
                m = TrainingMaterial(module=module, kind="IMAGE", order=order, title=title, original_name=name, size=len(data))
                m.file.save(name, ContentFile(data), save=True)
                order += 1
            if code == "EXTERNAL":
                # show the "video link" option: an external video instead of an upload
                TrainingMaterial.objects.create(module=module, kind="VIDEO", source="LINK", order=order, title=video,
                                                url=DEMO_VIDEO_LINK, original_name=f"{DEMO_PREFIX}link")
            else:
                data = VIDEO.read_bytes()
                m = TrainingMaterial(module=module, kind="VIDEO", order=order, title=video,
                                     original_name=f"{DEMO_PREFIX}video.mp4", size=len(data))
                m.file.save(f"{DEMO_PREFIX}video.mp4", ContentFile(data), save=True)
            for i, (text, options, correct) in enumerate(questions, 1):
                q = Question.objects.create(module=module, text=text, order=i)
                for j, o in enumerate(options):
                    Option.objects.create(question=q, text=o, is_correct=j == correct, order=j)
            n_img = len(IMAGES.get(code, []))
            self.stdout.write(f"  {module.title}: 2 PDFs, {f'{n_img} images, ' if n_img else ''}1 video, {len(questions)} questions")

    def load_users(self):
        sup, created = User.objects.get_or_create(
            email=f"supervisor{DEMO_DOMAIN}",
            defaults=dict(first_name="Sunita", last_name="Rao", role=User.Role.SUPERVISOR, mobile="9123456780"),
        )
        if created:
            sup.set_password(DEMO_PASSWORD)
            sup.save()
        sup2, created = User.objects.get_or_create(
            email=f"supervisor2{DEMO_DOMAIN}",
            defaults=dict(first_name="Amit", last_name="Shah", role=User.Role.SUPERVISOR, mobile="9123456781"),
        )
        if created:
            sup2.set_password(DEMO_PASSWORD)
            sup2.save()

        now = timezone.now()
        for i, (first, last, script) in enumerate(EMPLOYEES):
            email = f"{first.lower()}{DEMO_DOMAIN}"
            if User.objects.filter(email=email).exists():
                continue
            emp = User.objects.create_user(
                email=email, password=DEMO_PASSWORD, first_name=first, last_name=last,
                mobile=f"98{i:02d}0{i:02d}5{i:02d}"[:10], father_name=f"{chr(65 + i)}. {last}",
                aadhaar=f"9{i:02d}0000000{i:02d}"[:12], address=f"{10 + i} Industrial Area, Pune", state="Maharashtra", pincode=f"4110{i:02d}",
            )
            emp.date_joined = now - timedelta(days=80 - i * 3)
            emp.save(update_fields=["date_joined"])
            for n, (code, outcome, days_ago) in enumerate(script):
                when = now - timedelta(days=days_ago, hours=n)
                reviewer = sup if n % 3 else sup2
                self.play(emp, code, outcome, when, reviewer)
            self.stdout.write(f"  {emp.full_name}: {emp.__class__.objects.get(pk=emp.pk).level}")
        self.stdout.write(f"Demo logins (password {DEMO_PASSWORD}): supervisor{DEMO_DOMAIN}, supervisor2{DEMO_DOMAIN}, "
                          f"ravi{DEMO_DOMAIN}, vikram{DEMO_DOMAIN} and the other first names.")

    def play(self, emp, code, outcome, when, reviewer):
        emp.refresh_from_db()
        module = TrainingModule.objects.get(code=code)
        materials = list(module.materials.all())
        if outcome == "partial":
            materials = materials[:1]
        for m in materials:
            services.mark_material_done(emp, code, m.id)
        progress = ModuleProgress.objects.get(user=emp, module=module)
        ModuleProgress.objects.filter(pk=progress.pk).update(started_at=when - timedelta(hours=3))
        for i, m in enumerate(materials):
            MaterialCompletion.objects.filter(progress=progress, material=m).update(done_at=when - timedelta(hours=2 - i * 0.5))
        if outcome == "partial":
            return
        questions = list(module.questions.all())
        answers = {str(q.id): q.options.filter(is_correct=not (outcome == "fail" and k == 0)).first().id
                   for k, q in enumerate(questions)}
        attempt = services.submit_test(emp, code, answers)
        TestAttempt.objects.filter(pk=attempt.pk).update(submitted_at=when)
        if outcome == "pending":
            return
        if outcome == "fail":
            review.decide(attempt.pk, reviewer, review.REJECT, "One answer was wrong. Please revise the material and retake the test.")
        else:
            decision = review.PROMOTE if module.awards_level else review.APPROVE
            review.decide(attempt.pk, reviewer, decision, "Well done, keep it up!")
        reviewed_at = when + timedelta(hours=5)
        TestAttempt.objects.filter(pk=attempt.pk).update(reviewed_at=reviewed_at)
        ModuleProgress.objects.filter(pk=progress.pk, completed_at__isnull=False).update(completed_at=reviewed_at)

    # ------------------------------------------------------------------
    def clear(self):
        users = User.objects.filter(email__endswith=DEMO_DOMAIN)
        n_users = users.count()
        for u in users:
            if u.photo:
                u.photo.delete(save=False)
        users.delete()
        demo_texts = [q for (_, _, _, qs) in CONTENT.values() for (q, _, _) in qs]
        n_q, _ = Question.objects.filter(text__in=demo_texts).delete()
        mats = TrainingMaterial.objects.filter(original_name__startswith=DEMO_PREFIX)
        n_m = mats.count()
        for m in mats:
            if m.file:
                m.file.delete(save=False)
        mats.delete()
        self.stdout.write(self.style.SUCCESS(f"Removed {n_users} demo users, {n_m} demo files and demo questions."))
