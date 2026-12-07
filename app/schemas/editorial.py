"""
@file editorial.py
@description Editable sections of the editorial (v2) public site. Each model mirrors
a content contract in the frontend (content/contracts/index.ts), so the admin edits
exactly what the pages render. Keys start with `v2.` and sit beside the original
sections, which the current production site keeps using.

@author ChamathDilshanC
@created 2026-12-04
@lastModified 2026-12-08
"""

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, ConfigDict, Field, model_validator

from app.schemas.common import (
    CamelModel,
    Copy,
    ExternalUrl,
    Href,
    Line,
    LongCopy,
    MediaItem,
    MediaUrl,
    OptionalMediaUrl,
    Short,
    widget,
)

ACCENT = "Wrap words in [[double brackets]] to colour them lime."


class FocalImage(CamelModel):
    """An image with alt text and an optional focal point for cropping.

    `url` may be empty: the slot is not filled yet and the site leaves it blank.
    """

    url: OptionalMediaUrl
    alt: Annotated[str, Field(max_length=300, description="Leave empty if purely decorative.")] = ""
    focal_x: Annotated[float, Field(ge=0, le=100)] | None = None
    focal_y: Annotated[float, Field(ge=0, le=100)] | None = None


class SlotVideo(CamelModel):
    """An optional looping video laid over a block's image (which stays its still frame).

    Plays muted and looped; visitors who prefer reduced motion see the still image.
    """

    model_config = ConfigDict(json_schema_extra=widget("media", mediaSpec="video.landscape"))

    kind: Literal["video"] = "video"
    url: MediaUrl
    alt: Annotated[str, Field(max_length=300, description="Describes the video.")] = ""
    poster: MediaUrl | None = None


def _placeholders(count: int, order: str) -> object:
    """The section's own images/videos, shown wherever the owner chose no project."""
    return Field(
        max_length=count,
        title="Section images",
        description=(
            "Shown in every spot without a chosen project (pick projects above to show "
            f"theirs instead); publishing a project never changes them. Order: {order}"
        ),
        json_schema_extra=widget("gallery", mediaSpec="project.gallery"),
    )


def _slot(spec: str) -> dict[str, object]:
    """Form hint: render the image picker bound to a media requirements entry."""
    return widget("slot-image", mediaSpec=spec)


Two = Annotated[list[Short], Field(min_length=2, max_length=2, description="Exactly 2 lines.")]
Three = Annotated[list[Short], Field(min_length=3, max_length=3, description="Exactly 3 lines.")]
Phrases = Annotated[list[Short], Field(max_length=20)]
ProjectRef = Annotated[str, Field(max_length=80, json_schema_extra=widget("project-ref"))]


class Labeled(CamelModel):
    label: Short
    text: Copy


class Titled(CamelModel):
    title: Short
    body: Copy


# --- global -------------------------------------------------------------------


class Social(CamelModel):
    network: Literal["github", "linkedin", "email", "website", "x", "instagram", "youtube", "vimeo"]
    label: Short
    href: Href


class Portraits(CamelModel):
    hero: Annotated[FocalImage, Field(json_schema_extra=_slot("profile.hero"))]
    about: Annotated[FocalImage, Field(json_schema_extra=_slot("profile.about"))]
    quote: Annotated[FocalImage, Field(json_schema_extra=_slot("profile.quote"))]
    contact: Annotated[FocalImage, Field(json_schema_extra=_slot("profile.contact"))]
    avatar: Annotated[FocalImage, Field(json_schema_extra=_slot("profile.avatar"))]


class Brand(CamelModel):
    logo: Annotated[FocalImage | None, Field(json_schema_extra=_slot("brand.logo"))] = None
    signature: Annotated[
        FocalImage | None, Field(json_schema_extra=_slot("brand.signature"))
    ] = None


class Profile(CamelModel):
    name: Short
    wordmark: Short = Field(description="Lower-case wordmark used when no logo is set.")
    hero_letters: Three = Field(description="The giant hero word split into three rows.")
    role: Short
    monogram: Annotated[str, Field(max_length=6)]
    location: Short
    availability: Short
    email: Annotated[str, Field(max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
    summary: Line
    socials: Annotated[list[Social], Field(max_length=12)]
    portraits: Portraits
    brand: Brand = Brand()


class NavLink(CamelModel):
    label: Short
    href: Href


class PrimaryLink(NavLink):
    key: Literal["home", "work", "about", "thoughts", "contact"]


class EditorialNavigation(CamelModel):
    primary: Annotated[list[PrimaryLink], Field(max_length=8)]
    secondary: Annotated[list[NavLink], Field(max_length=8)]


# --- home ---------------------------------------------------------------------


class Phase(CamelModel):
    number: Annotated[str, Field(max_length=6)]
    label: Annotated[str, Field(max_length=24)]


class HeroCopy(CamelModel):
    slogan: Three
    phases: Annotated[list[Phase], Field(min_length=1, max_length=4)]
    index_label: Annotated[str, Field(max_length=20)]
    year: Annotated[str, Field(max_length=10)]
    disciplines: Annotated[list[Short], Field(max_length=8)]


class Statement(CamelModel):
    image: Annotated[FocalImage, Field(json_schema_extra=_slot("home.statement"))]
    lead: Line
    continuation: Copy
    callout: Short
    body: Copy


class Gallery(CamelModel):
    project_slugs: Annotated[list[ProjectRef], Field(max_length=6, title="Projects, in order")]
    placeholders: Annotated[list[MediaItem], _placeholders(6, "one per frame.")] = []


class Principles(CamelModel):
    image: Annotated[FocalImage, Field(json_schema_extra=_slot("home.principles"))]
    eyebrow: Two
    tag: Short
    title: Three
    panel_title: Three
    cards: Annotated[list[Labeled], Field(max_length=4)]
    panel_image: Annotated[FocalImage, Field(json_schema_extra=_slot("home.principles-panel"))]
    panel_video: Annotated[
        SlotVideo | None,
        Field(description="Optional. Plays over the panel image, which stays its still frame."),
    ] = None
    panel_statement: Copy


class Settle(CamelModel):
    image: Annotated[FocalImage, Field(json_schema_extra=_slot("home.settle"))]
    video: Annotated[
        SlotVideo | None,
        Field(description="Optional. Desktop plays it beside the band image, its still frame."),
    ] = None
    tag: Short
    title: Two
    subline: Two
    source: Short
    modules: Annotated[list[Labeled], Field(max_length=6)]


class SelectedWork(CamelModel):
    title: Two
    label: Two
    statement: Two
    body: Copy
    cover_image: Annotated[
        FocalImage,
        Field(
            title="Right image",
            description="One picture for the whole right side: its top and bottom halves "
            "slide together as the section comes into view. Empty: the first project's cover.",
            json_schema_extra=_slot("home.selected-cover"),
        ),
    ] = FocalImage(url="")
    project_slugs: Annotated[
        list[ProjectRef],
        Field(
            max_length=6,
            title="Projects, in order",
            description="The first three show as thumbnails with their title, summary and a "
            "link to the case study.",
        ),
    ]
    placeholders: Annotated[
        list[MediaItem],
        _placeholders(5, "the three thumbnails, then the right-side image (a fifth is unused)."),
    ] = []

    @model_validator(mode="before")
    @classmethod
    def _drop_bottom_image(cls, data: Any) -> Any:
        """Lets content saved with the former separate bottom image load.

        The right side now shows one image split across its two frames, so the
        old `detailImage` is dropped on load (its file stays in the media
        library). Without this, `extra="forbid"` would reject that content.
        """
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if k not in ("detailImage", "detail_image")}
        return data


class Archive(CamelModel):
    word: Short
    statement: Two
    storage_label: Short
    storage_aside: Short


class Discipline(CamelModel):
    index: Annotated[str, Field(max_length=6)]
    title: Short
    description: Annotated[Copy, Field(description=ACCENT)]


class Disciplines(CamelModel):
    items: Annotated[list[Discipline], Field(max_length=8)]


class Unknown(CamelModel):
    image: Annotated[FocalImage, Field(json_schema_extra=_slot("home.unknown"))]
    keywords: Phrases
    image_statement: Three
    title_top: Short
    title_bottom: Short
    intro: Copy
    mono: Copy
    second_image: Annotated[FocalImage, Field(json_schema_extra=_slot("home.unknown-detail"))]
    closing_statement: Two
    closing_mono: Two
    closing_image_statement: Two


class EmblemSide(CamelModel):
    body: Copy
    emphasis: Line


class Emblem(CamelModel):
    ring: Line = Field(description="Text running around the circular emblem.")
    left: EmblemSide
    right: EmblemSide
    word: Short
    caption: Short


class Pillars(CamelModel):
    items: Annotated[list[Titled], Field(max_length=4)]


class Quote(CamelModel):
    text: Copy
    attribution: Short


class TestimonialItem(CamelModel):
    quote: Copy
    name: Short = Field(description="Who said it. Publish only quotes you have permission to use.")
    role: Short = ""
    company: Short = ""
    project_slug: ProjectRef = Field(default="", title="Related project")
    visible: bool = True


class EditorialTestimonials(CamelModel):
    """Quotes from people you worked with. Hidden on the site while none is visible."""

    heading: Two
    aside: Short = ""
    items: Annotated[list[TestimonialItem], Field(max_length=20)] = []


class Spotlight(CamelModel):
    project_slug: ProjectRef
    label: Two
    heading: Two
    code: Annotated[str, Field(max_length=12)]
    placeholders: Annotated[
        list[MediaItem], _placeholders(2, "the cover image, then the media panel (image or video).")
    ] = []


class Maxim(CamelModel):
    text: Line
    attribution: Short


class Practice(CamelModel):
    lead: Line
    dim: Line
    note: Line


class HomeAboutBlock(CamelModel):
    greeting: Annotated[str, Field(max_length=10)]
    tagline: Line
    statement: Copy
    maxim: Maxim
    practice: Practice
    services: Annotated[list[Short], Field(max_length=12)]


HomeBlockKey = Literal[
    "hero",
    "statement",
    "gallery",
    "principles",
    "settle",
    "selected-work",
    "archive",
    "disciplines",
    "unknown",
    "emblem",
    "pillars",
    "quote",
    "spotlight",
    "testimonials",
    "about",
]


class HomeBlock(CamelModel):
    block: HomeBlockKey
    visible: bool = True


def _unique_blocks(blocks: list[HomeBlock]) -> list[HomeBlock]:
    if len({b.block for b in blocks}) != len(blocks):
        raise ValueError("each block may appear only once")
    return blocks


class HomeLayout(CamelModel):
    blocks: Annotated[
        list[HomeBlock],
        Field(max_length=15, description="Top to bottom. Hidden or removed blocks are not shown."),
        AfterValidator(_unique_blocks),
    ]


# --- pages --------------------------------------------------------------------


class ProcessStep(CamelModel):
    number: Annotated[str, Field(max_length=6)]
    title: Short
    body: Copy
    included: Annotated[list[Line], Field(max_length=10)]


class Tool(CamelModel):
    name: Short
    role: Short


class Record(CamelModel):
    """One education entry, award or certification."""

    title: Short
    organisation: Short = ""
    period: Annotated[str, Field(max_length=40)] = ""
    detail: Line = ""
    link: ExternalUrl | None = None


class AboutVideo(CamelModel):
    """A video shown on the About page. It never plays by itself."""

    model_config = ConfigDict(json_schema_extra=widget("media", mediaSpec="video.landscape"))

    kind: Literal["image", "video"] = "video"
    url: MediaUrl
    alt: Annotated[str, Field(max_length=300, description="Shown as the video's title.")] = ""
    poster: MediaUrl | None = None


class AboutContent(CamelModel):
    intro: Copy
    principles: Annotated[list[Labeled], Field(max_length=6)]
    process: Annotated[list[ProcessStep], Field(max_length=8)]
    toolbox: Annotated[list[Tool], Field(max_length=20)]
    education: Annotated[
        list[Record], Field(max_length=20, description="The section is hidden while empty.")
    ] = []
    recognition: Annotated[
        list[Record], Field(max_length=20, description="Awards and certifications.")
    ] = []
    videos: Annotated[list[AboutVideo], Field(max_length=6)] = []


class PageMeta(CamelModel):
    """Search and social text for one page."""

    title: Annotated[str, Field(max_length=70, description="Aim for 60 characters or fewer.")]
    description: Annotated[
        str, Field(max_length=200, description="Aim for 120–160 characters.")
    ]


class ContactCopy(CamelModel):
    meta: PageMeta
    heading: Short
    statement: Line
    socials_label: Short
    intro: Copy = Field(description="Your email address is appended to this sentence.")
    categories: Annotated[
        list[Short],
        Field(min_length=1, max_length=12, description="Choices for the contact form's topic."),
    ] = ["Project enquiry", "Job opportunity", "Collaboration", "Something else"]


class ChatSuggestion(CamelModel):
    question: Short
    answer: LongCopy = Field(
        default="",
        description="Optional. Shown at once; leave empty to let the assistant answer.",
    )


class ChatSettings(CamelModel):
    """The AI assistant that answers questions from published content."""

    enabled: bool = Field(
        default=True,
        description="Off removes the assistant from the site, and the API refuses questions.",
    )
    show_on_about: bool = Field(default=True, title="Show panel on the About page")
    show_launcher: bool = Field(default=True, title="Show floating button on every page")
    heading: Short = "Ask about my work"
    greeting: Copy = "Ask me about my work, projects or experience."
    placeholder: Short = "Type your question"
    suggestions: Annotated[list[ChatSuggestion], Field(max_length=6)] = []
    disclaimer: Line = (
        "Answers are generated by AI and can be wrong. Your question is sent to an AI "
        "provider, so leave out private details."
    )


class WorkCopy(CamelModel):
    meta: PageMeta
    heading: Short


class ThoughtsCopy(CamelModel):
    meta: PageMeta
    heading: Short
    kicker: Short = ""
    statement: Two


class Seo(CamelModel):
    site_name: Short
    default_title: Annotated[str, Field(max_length=70)]
    default_description: Annotated[str, Field(max_length=200)]
    social_image: Annotated[FocalImage | None, Field(json_schema_extra=_slot("seo.social"))] = None
    home: PageMeta
    about: PageMeta


class LegalSection(CamelModel):
    title: Short
    paragraphs: Annotated[list[Copy], Field(max_length=20)]
    bullets: Annotated[list[Line], Field(max_length=20)] = []


class Legal(CamelModel):
    title: Short
    intro: LongCopy
    updated_at: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="YYYY-MM-DD")]
    sections: Annotated[list[LegalSection], Field(max_length=30)]


class Credits(CamelModel):
    """Third-party credits that must stay visible, shown in the footer."""

    label: Short = ""
    href: ExternalUrl | None = None


# --- interface text -----------------------------------------------------------

Label = Annotated[str, Field(min_length=1, max_length=80)]
Sentence = Annotated[str, Field(min_length=1, max_length=300)]


class FooterText(CamelModel):
    """Footer."""

    rights: Label = "All work, all rights."
    back_to_top: Label = "Back to top"
    not_found_link: Label = "404"


class AssistantText(CamelModel):
    """Assistant buttons."""

    launcher: Label = "Ask me"
    close: Label = "Close"
    question_label: Label = "Your question"
    send: Label = "Ask"
    stop: Label = "Stop"
    retry: Label = "Try again"
    thinking: Label = "Thinking…"


class HomeText(CamelModel):
    """Home page labels."""

    socials: Label = "Socials"
    services: Label = "Things I do"
    work_link: Label = "View the work"
    shipped_in: Label = "Shipped in"
    case_study_link: Label = "Read the case study"
    technologies: Label = "technologies"
    phase_prefix: Label = "Phase/"
    module_prefix: Label = "Mod —"
    demo_caption: Label = "product demo"


class AboutText(CamelModel):
    """About page headings."""

    title: Label = "About"
    principles: Label = "How I"
    principles_accent: Label = "work"
    process: Label = "Process"
    step: Label = "Step —"
    experience: Label = "Experience"
    range_joiner: Label = "to"
    present: Label = "Present"
    view_document: Label = "View —"
    education: Label = "Education"
    recognition: Label = "Recognition"
    videos: Label = "Videos"
    skills: Label = "Skills & tools"
    toolbox: Label = "Toolbox"
    contact_link: Label = "Start a conversation"


class ProjectText(CamelModel):
    """Work list and project pages."""

    overview: Label = "Project"
    explore_first: Label = "Explore the"
    explore_second: Label = "full experience"
    live_link: Label = "Live project"
    demo_link: Label = "Watch the demo"
    source_link: Label = "View the source"
    index: Label = "Indx"
    released: Label = "Released"
    type_of_work: Label = "Type of work"
    built_with: Label = "Built with"
    source: Label = "Source"
    open_source: Label = "Open source on GitHub"
    private_source: Label = "Private repository"
    introduction: Label = "Introduction"
    audience: Label = "Audience"
    challenge: Label = "Challenge"
    solution: Label = "Solution"
    results: Label = "Results"
    architecture: Label = "Architecture"
    architecture_heading: Label = "How it fits together"
    part: Label = "Part —"
    achievements: Label = "Achievements"
    features: Label = "What it does"
    stack: Label = "Stack"
    technologies: Label = "Technologies"
    gallery: Label = "Gallery"
    more: Label = "More projects"


class ArticleText(CamelModel):
    """Article list and article pages."""

    by: Label = "By"
    min_read: Label = "min read"
    written_by: Label = "Written by"
    reading_time: Label = "Reading time"
    minute: Label = "minute"
    minutes: Label = "minutes"
    tags: Label = "Tags"
    previous: Label = "Previous"
    next: Label = "Next"
    neighbour_by: Label = "by"
    more: Label = "More thoughts"


class ContactText(CamelModel):
    """Contact form."""

    first_name: Label = "First name"
    last_name: Label = "Last name"
    email: Label = "Your email"
    message: Sentence = "Message"
    topic: Label = "Topic"
    topic_placeholder: Label = "Choose a topic"
    submit: Label = "Send message"
    sending: Label = "Sending…"
    success: Sentence = "Thank you. Your message has been sent."
    privacy_note: Sentence = "Your message is emailed to me and used only to reply. See the"
    privacy_link: Label = "Privacy Policy"


class LegalText(CamelModel):
    """Legal pages."""

    updated: Label = "Updated:"


class NotFoundText(CamelModel):
    """Page not found (404)."""

    page_title: Label = "Page not found"
    heading: Label = "Expected 200"
    heading_second: Label = "Got"
    code: Label = "404"
    message: Sentence = "This route was never deployed. Let’s get you back on the main branch."
    link: Label = "Take me home"


class InterfaceCopy(CamelModel):
    """Fixed words of the page templates: labels, headings and buttons."""

    footer: FooterText = Field(default_factory=FooterText, title="Footer")
    assistant: AssistantText = Field(default_factory=AssistantText, title="Assistant buttons")
    home: HomeText = Field(default_factory=HomeText, title="Home page labels")
    about: AboutText = Field(default_factory=AboutText, title="About page headings")
    project: ProjectText = Field(default_factory=ProjectText, title="Work list and project pages")
    article: ArticleText = Field(
        default_factory=ArticleText, title="Article list and article pages"
    )
    contact: ContactText = Field(default_factory=ContactText, title="Contact form")
    legal: LegalText = Field(default_factory=LegalText, title="Legal pages")
    not_found: NotFoundText = Field(default_factory=NotFoundText, title="Page not found (404)")

# --- registry -----------------------------------------------------------------

# (key, title, group, description, model)
EDITORIAL_SECTIONS: tuple[tuple[str, str, str, str, type[CamelModel]], ...] = (
    ("v2.profile", "Profile & branding", "New site · Global",
     "Name, role, contact details, social links, portraits, logo and signature.", Profile),
    ("v2.navigation", "Navigation", "New site · Global",
     "Header and footer links.", EditorialNavigation),
    ("v2.seo", "SEO defaults", "New site · Global",
     "Site-wide titles, descriptions and the social sharing image.", Seo),
    ("v2.chat", "AI assistant", "New site · Global",
     "Visibility and wording of the portfolio assistant.", ChatSettings),
    ("v2.interface", "Interface text", "New site · Global",
     "Labels, headings and buttons built into the page layouts.", InterfaceCopy),
    ("v2.home.layout", "Home layout", "New site · Home",
     "Order and visibility of the home page blocks.", HomeLayout),
    ("v2.home.hero", "Hero", "New site · Home",
     "First screen: slogan, phases and discipline list.", HeroCopy),
    ("v2.home.statement", "Opening statement", "New site · Home",
     "Image and statement under the hero.", Statement),
    ("v2.home.gallery", "Floating gallery", "New site · Home",
     "Projects shown as floating frames.", Gallery),
    ("v2.home.principles", "Principles", "New site · Home",
     "Split screen with principle cards.", Principles),
    ("v2.home.settle", "Engineering phase", "New site · Home",
     "Full-width band with process modules.", Settle),
    ("v2.home.selected-work", "Selected work", "New site · Home",
     "Lime section featuring chosen projects.", SelectedWork),
    ("v2.home.archive", "Archive", "New site · Home",
     "Giant word and archive statement.", Archive),
    ("v2.home.disciplines", "Disciplines", "New site · Home",
     "Numbered list of what you do.", Disciplines),
    ("v2.home.unknown", "Debugging the unknown", "New site · Home",
     "Two-image split with statements.", Unknown),
    ("v2.home.emblem", "Emblem", "New site · Home",
     "Circular emblem with two columns.", Emblem),
    ("v2.home.pillars", "Pillars", "New site · Home",
     "Frontend, backend and cloud columns.", Pillars),
    ("v2.home.quote", "Quote", "New site · Home",
     "Lime quote block.", Quote),
    ("v2.home.spotlight", "Spotlight", "New site · Home",
     "One featured case study.", Spotlight),
    ("v2.home.testimonials", "Testimonials", "New site · Home",
     "Quotes from clients and colleagues.", EditorialTestimonials),
    ("v2.home.about", "About block", "New site · Home",
     "Greeting, statement, maxim and services.", HomeAboutBlock),
    ("v2.about", "About page", "New site · Pages",
     "Introduction, principles, process and toolbox.", AboutContent),
    ("v2.page.work", "Work page", "New site · Pages",
     "Heading and search text for /work.", WorkCopy),
    ("v2.page.thoughts", "Thoughts page", "New site · Pages",
     "Heading, statement and search text for /thoughts.", ThoughtsCopy),
    ("v2.page.credentials", "Credentials page", "New site · Pages",
     "Heading, statement and search text for /credentials.", ThoughtsCopy),
    ("v2.page.contact", "Contact page", "New site · Pages",
     "Heading, statement and introduction on /contact.", ContactCopy),
    ("v2.legal.privacy", "Privacy policy", "New site · Legal",
     "Review carefully before publishing.", Legal),
    ("v2.legal.terms", "Terms of use", "New site · Legal",
     "Review carefully before publishing.", Legal),
)
