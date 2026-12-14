from pydantic import BaseModel, EmailStr, ConfigDict, field_validator, Field, model_validator
from typing import Optional, List, Any
from datetime import date, datetime
from enum import Enum
import re

from app.models.user import UserRole

# GitHub's own rule: 1-39 letters, digits or single hyphens, not starting or ending with one.
GITHUB_LOGIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9]|-(?=[a-z0-9])){0,38}$")


def _early_learning_eligible(birth_date: Optional[date]) -> bool:
    """Whether the "Kichkinalar uchun" nav link should show for this
    student — a single coarse cutoff (age < 12), distinct from
    early_learning.py's per-MODULE _is_age_eligible (which checks each
    module's own age_min/age_max +/- a grace band). Duplicated rather than
    imported from that endpoints module to avoid a schemas-depends-on-
    endpoints layering violation; keep the age-from-birth_date arithmetic
    in sync with _age_from_birth_date there if either changes.

    Most accounts have no birth_date synced yet (see early_learning.py's
    _is_age_eligible docstring) — unknown stays permissive, same "can only
    ever exclude a CONFIRMED mismatch" policy, so the nav link never
    disappears out from under an account that just hasn't synced this
    field yet.
    """
    if birth_date is None:
        return True
    today = date.today()
    age = today.year - birth_date.year - (
        (today.month, today.day) < (birth_date.month, birth_date.day)
    )
    return age < 12


# --- ACHIEVEMENT SCHEMAS ---
class AchievementRead(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    badge_image_url: Optional[str] = None
    points_reward: int = 0
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- USER SCHEMAS ---
class UserBase(BaseModel):
    username: str
    email: EmailStr
    full_name: Optional[str] = None


class UserCreate(UserBase):
    password: str
    # Role is intentionally NOT exposed on the public registration schema.
    # Caller-supplied roles let any anonymous request register as teacher.
    # auth_service.register_new_student always forces UserRole.student.

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("Username kamida 3 ta belgi bo'lishi kerak")
        return v

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 8:
            raise ValueError("Parol kamida 8 ta belgi bo'lishi kerak")
        return v


class UserUpdate(BaseModel):
    username: Optional[str] = None
    email: Optional[EmailStr] = None
    full_name: Optional[str] = None
    bio: Optional[str] = None
    avatar_url: Optional[str] = None
    phone: Optional[str] = None
    # "" clears it; otherwise stored lowercase (GitHub logins are case-insensitive).
    github_username: Optional[str] = None

    @field_validator("github_username")
    @classmethod
    def clean_github_username(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip().lstrip("@").lower()
        if v and not GITHUB_LOGIN_RE.match(v):
            raise ValueError("GitHub login noto'g'ri: faqat harf, raqam va '-' (39 belgigacha)")
        return v

    @field_validator("username", "full_name", "bio", "phone")
    @classmethod
    def strip_strings(cls, v: Optional[str]) -> Optional[str]:
        return v.strip() if v else v

    @field_validator("avatar_url")
    @classmethod
    def validate_avatar_url_length(cls, v: Optional[str]) -> Optional[str]:
        # students.avatar_url is VARCHAR(512). The dedicated POST
        # /student/avatar endpoint always writes a short "/uploads/avatars/
        # {filename}" path, but this generic PUT accepts whatever string a
        # client sends — and a client that sends an inline base64 data URI
        # (e.g. a raw <input type="file"> read as a data: URL instead of a
        # real upload) silently crashed with an uncaught
        # StringDataRightTruncationError 500 once it hit the DB. Reject it
        # here with a clear 422 instead of letting the DB do it.
        if v and len(v) > 512:
            raise ValueError(
                "avatar_url juda uzun (maksimal 512 belgi). Rasmni "
                "to'g'ridan-to'g'ri emas, /student/avatar endpoint orqali yuklang."
            )
        return v


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6, max_length=72)


class UserRead(BaseModel):
    id: int
    username: str
    # Deliberately `str`, not `EmailStr`: this is an OUTPUT schema reading
    # back whatever is already in the DB. gennis/turon-synced accounts get a
    # synthetic email (f"{username}@{source}.uz" or whatever the source
    # system's own record holds) that a real person never typed and never
    # confirmed — EmailStr's stricter checks (e.g. rejecting reserved-use
    # domains) can reject values that are already stored, which crashed
    # /auth/login with a 500 for an otherwise-successful login. Format
    # validation belongs on the way in (UserCreate.email), where it protects
    # a real user's own registration — not on the way out, where the account
    # already exists and a synthetic email is a normal, expected shape.
    email: str

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, v):
        if isinstance(v, str):
            return v.replace(" ", "")
        return v

    # Optional maydonlar: bazada null bo'lsa default qiymat oladi
    full_name: Optional[str] = Field(default=None)
    bio: Optional[str] = Field(default=None)
    avatar_url: Optional[str] = Field(default=None)

    @field_validator("avatar_url", mode="before")
    @classmethod
    def empty_avatar_to_none(cls, v):
        return v if v else None

    # True for a demo visitor — the client limits its UI to the demo course.
    is_demo: bool = False
    # True when name and photo come from gennis-v2 / turon-v2 and are read-only here.
    identity_managed: bool = False

    # Role: Agar bazada kutilmagan rol yoki bo'sh (NULL) bo'lsa xato bermasligi uchun
    role: UserRole

    @field_validator("role", mode="before")
    @classmethod
    def set_default_role(cls, v):
        if v == UserRole.teacher or v == "teacher":
            return UserRole.teacher
        return UserRole.student

    # Default qiymatlar bilan himoyalash
    current_level: Optional[str] = Field(default="Beginner")
    total_points: int = Field(default=0)
    is_active: bool = Field(default=True)
    phone: Optional[str] = Field(default=None)
    github_username: Optional[str] = Field(default=None)
    balance: int = Field(default=0)
    surname: Optional[str] = Field(default=None)
    created_at: datetime

    # Yutuqlar: ORM dagi `student_achievements` (join jadval) bo'yicha
    # to'plab beriladi. Avval bu maydon `achievements` deb belgilangan edi,
    # lekin Student modelida bu nomda relationship yo'q — natijada UI doim
    # bo'sh list olar edi. Endi `student_achievements` orqali to'plab,
    # nested `Achievement` ma'lumotini chiqaramiz.
    achievements: List[AchievementRead] = Field(default_factory=list)

    # Not the raw birth_date itself (no reason to hand that to the
    # frontend) — just the derived yes/no the sidebar needs. See
    # _early_learning_eligible's docstring above.
    early_learning_eligible: bool = Field(default=True)

    # Derived from turon_id, not exposing the raw id itself — the frontend
    # only needs to know which source system this account synced from (e.g.
    # to show turon-only UI like the class filter on the teacher ranking
    # page), never the numeric id.
    is_turon: bool = Field(default=False)

    @model_validator(mode="before")
    @classmethod
    def collect_achievements(cls, data: Any) -> Any:
        # `from_attributes=True` rejimida `data` ORM model bo'lishi mumkin.
        if isinstance(data, dict):
            return data
        # Pydantic v2 dict update qila olmaydi — yangi dict yasaymiz.
        try:
            base = {k: getattr(data, k, None) for k in cls.model_fields.keys()}
        except Exception:
            return data

        # `student_achievements` — lazy-loaded relationship. Accessing it
        # outside an active async session context (or without eager-loading)
        # can raise (e.g. MissingGreenlet), not just return empty — that
        # failure must NOT also take early_learning_eligible down with it,
        # which is exactly what happened when both lived in one try/except:
        # the exception skipped the eligibility computation entirely and it
        # silently fell back to the field's bare default. Two independent
        # try/excepts now, so a birth_date-only login response no longer
        # depends on the achievements relationship resolving cleanly.
        try:
            joined = getattr(data, "student_achievements", None) or []
            # Sodda dict ko'rinishida qaytaramiz, AchievementRead esa
            # `from_attributes` orqali maydonlarni xaritaga soladi.
            base["achievements"] = [
                a for a in (getattr(sa, "achievement", None) for sa in joined) if a is not None
            ]
        except Exception:
            base["achievements"] = []

        try:
            base["early_learning_eligible"] = _early_learning_eligible(
                getattr(data, "birth_date", None)
            )
        except Exception:
            base["early_learning_eligible"] = True

        base["is_turon"] = getattr(data, "turon_id", None) is not None

        return base

    # Pydantic v2 uchun sozlama
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        arbitrary_types_allowed=True
    )


class TeacherRosterStudent(UserRead):
    """A student as their own teacher sees them in the roster (GET /groups/, GET /flows/). The
    presence fields live only here, never on UserRead: GET /groups/{id}, /auth/me and the student
    endpoints all serialize UserRead."""
    last_login_at: Optional[datetime] = None
    last_seen_at: Optional[datetime] = None


# --- AUTH SCHEMAS ---
class UserLogin(BaseModel):
    username: str
    password: str


class SSOLogin(BaseModel):
    """POST /auth/sso body — see docs/CLASSROOM_SSO_FOR_STUDENT_PLATFORM.md.

    Bounds are deliberately generous (a real HS256 JWT with these claims
    runs a few hundred characters) but still reject obvious garbage before
    it reaches jwt.decode.
    """
    token: str = Field(..., min_length=20, max_length=4096)


class TokenPayload(BaseModel):
    sub: Optional[int] = None
    exp: Optional[int] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead

class DemoStart(BaseModel):
    """A demo visitor types just a first and last name."""
    first_name: str
    last_name: str

    @field_validator("first_name", "last_name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        v = " ".join((v or "").split())
        if not (2 <= len(v) <= 40):
            raise ValueError("Ism va familiya 2–40 ta belgi bo'lishi kerak")
        # letters (any alphabet), apostrophes, hyphen, spaces — no digits/links/markup
        if not all(c.isalpha() or c in " -'’ʻʼ`" for c in v):
            raise ValueError("Ism va familiyada faqat harflar bo'lishi mumkin")
        return v
