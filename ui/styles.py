"""Design tokens for the chat surface, defined once.

Every colour hex in the built CSS comes from `COLORS` and is emitted a single
time as a custom property in `:root`; the rest of the sheet only uses `var()`.
Sizes follow the 4px scale in `docs/design/rag-chef-resep-indonesia.md` (12 /
16 / 24 for layout, 44px targets, 48px composer) and the type sizes named there.
No gradient, no resting shadow, no glass, no emoji.
"""

from __future__ import annotations

COLORS: dict[str, str] = {
    "ground": "#F6F4EE",
    "surface": "#FFFFFF",
    "sunken": "#EFEBE2",
    "ink": "#24211C",
    "muted": "#575247",
    "accent": "#2E6B4E",
    "accent-strong": "#24563E",
    "accent-soft": "#E6F0E9",
    "accent-ink": "#1F5138",
    "guard-soft": "#F7EFDC",
    "guard-ink": "#5A4210",
    "danger-soft": "#F8E9E5",
    "danger": "#9A2E22",
}

FONT_STACK = '"Segoe UI", system-ui, -apple-system, "Helvetica Neue", Arial, sans-serif'

_ROOT = ";".join(f"--rq-{name}:{value}" for name, value in COLORS.items())

CSS = f"""<style>
:root{{{_ROOT};--rq-font:{FONT_STACK};
--rq-s2:8px;--rq-s3:12px;--rq-s4:16px;--rq-s6:24px;--rq-r:8px;--rq-r-lg:12px;--rq-pill:999px;}}

/* Streamlit shell */
.stApp{{background:var(--rq-ground);color:var(--rq-ink);font-family:var(--rq-font);}}
[data-testid="stHeader"]{{background:transparent;}}
[data-testid="stDecoration"]{{display:none;}}
[data-testid="stToolbar"],#MainMenu,footer{{visibility:hidden;height:0;}}
[data-testid="stSidebar"]{{background:var(--rq-sunken);width:232px!important;
min-width:232px!important;}}
[data-testid="stSidebarContent"]{{padding:0!important;display:block!important;}}
[data-testid="stSidebarUserContent"]{{padding:var(--rq-s6)!important;
width:232px!important;min-width:232px!important;box-sizing:border-box!important;
margin:0 0 0 -10px!important;}}
[data-testid="stSidebarHeader"]{{height:0;padding:0;position:relative;}}
[data-testid="stLogoSpacer"]{{display:none;}}
[data-testid="stSidebarCollapseButton"]{{position:absolute;top:0;right:0;}}
[data-testid="stSidebarCollapseButton"] button{{min-height:44px;min-width:44px;
color:var(--rq-muted);}}
[data-testid="stSidebarResizeHandle"]{{display:none;}}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"]{{gap:var(--rq-s3);}}
.stMainBlockContainer,.block-container{{max-width:1080px;
padding:var(--rq-s4) var(--rq-s6) var(--rq-s3);}}
[data-testid="stBottom"]{{background:var(--rq-surface);}}
[data-testid="stBottom"] > div{{background:var(--rq-surface);}}
[data-testid="stBottomBlockContainer"]{{max-width:1080px;padding:var(--rq-s3) var(--rq-s6)
var(--rq-s4);margin:0 auto;}}
button,input,textarea{{font-family:var(--rq-font);}}
p,li,span,div{{overflow-wrap:break-word;}}

/* Sidebar */
@media (min-width:821px){{
  [data-testid="stSidebarUserContent"] [data-testid="stVerticalBlock"]{{
  display:flex;flex-direction:column;min-height:calc(100vh - 72px);}}
  .st-key-reset{{margin-top:auto;}}
}}
.rq-brand-name{{font-size:18px;line-height:1.2;font-weight:700;letter-spacing:-.01em;}}
.rq-brand-sub{{margin:4px 0 0;color:var(--rq-muted);font-size:13px;line-height:1.5;}}
.rq-nav-active{{display:block;background:var(--rq-surface);border-radius:var(--rq-r);
padding:var(--rq-s3);font-size:14px;font-weight:700;}}
.rq-side-note{{margin:0;color:var(--rq-muted);font-size:13px;line-height:1.5;}}
.st-key-reset button{{background:transparent;color:var(--rq-ink);border:0;box-shadow:none;
min-height:44px;padding:0 var(--rq-s3);justify-content:flex-start;width:100%;}}
.st-key-reset button:hover{{background:var(--rq-surface);color:var(--rq-ink);}}
.st-key-reset button p{{font-size:14px;font-weight:700;}}

/* Header */
.rq-head{{padding:var(--rq-s2) 0 var(--rq-s4);}}
.rq-app-title{{font-size:24px;line-height:1.25;letter-spacing:-.01em;margin:0;font-weight:600;}}
.rq-sub{{margin:4px 0 0;color:var(--rq-muted);font-size:16px;line-height:1.6;max-width:62ch;}}

/* Thread */
.st-key-thread,div.st-key-thread{{height:calc(100vh - 205px)!important;min-height:420px;
flex:0 0 auto!important;overflow-y:auto;}}
.st-key-thread{{display:flex;flex-direction:column;gap:var(--rq-s6);
padding:var(--rq-s4) 0 var(--rq-s6);}}
.st-key-thread [data-testid="stVerticalBlock"]{{gap:var(--rq-s6);}}
.rq-row{{display:grid;grid-template-columns:36px minmax(0,1fr);gap:var(--rq-s3);align-items:start;}}
.rq-avatar{{width:36px;height:36px;border-radius:50%;display:grid;place-items:center;
font-size:14px;font-weight:700;}}
.rq-user-av{{background:var(--rq-sunken);color:var(--rq-ink);}}
.rq-chef-av{{background:var(--rq-accent);color:var(--rq-surface);}}
.rq-body{{min-width:0;}}
.rq-bubble{{padding:var(--rq-s4);border-radius:var(--rq-r-lg);font-size:16px;
line-height:1.55;max-width:100%;overflow-wrap:break-word;}}
.rq-user-b{{background:var(--rq-sunken);}}
.rq-chef-b{{background:var(--rq-surface);}}
.rq-recipe-title{{font-size:28px;line-height:1.15;letter-spacing:-.02em;
margin:0 0 var(--rq-s3);font-weight:700;}}
.rq-lead{{margin:0 0 var(--rq-s4);}}
.rq-lead:last-child{{margin-bottom:0;}}
.rq-part{{margin-top:var(--rq-s6);}}
.rq-part-title{{font-size:18px;line-height:1.4;margin:0 0 var(--rq-s3);font-weight:700;}}
.rq-ingredients{{margin:0;padding-left:var(--rq-s6);column-count:2;column-gap:32px;}}
.rq-ingredients li{{margin:0 0 var(--rq-s2);break-inside:avoid;padding-left:4px;}}
.rq-steps{{margin:0;padding-left:var(--rq-s6);}}
.rq-steps li{{margin:0 0 var(--rq-s3);padding-left:4px;}}
.rq-steps li::marker{{color:var(--rq-accent);font-weight:700;}}
.rq-tip{{margin:var(--rq-s6) 0 0;background:var(--rq-accent-soft);
color:var(--rq-accent-ink);padding:var(--rq-s3);border-radius:var(--rq-r);
font-size:16px;line-height:1.55;}}
.rq-source{{margin:var(--rq-s4) 0 0;color:var(--rq-muted);font-size:13px;line-height:1.5;}}

/* Notices */
.rq-notice{{padding:var(--rq-s4);border-radius:var(--rq-r-lg);max-width:62ch;
overflow-wrap:break-word;}}
.rq-notice p{{margin:0;font-size:16px;line-height:1.55;}}
.rq-guard{{background:var(--rq-guard-soft);color:var(--rq-guard-ink);}}
.rq-error{{background:var(--rq-danger-soft);color:var(--rq-ink);}}
.rq-error-inline{{background:transparent;padding:0;}}
.rq-error-title{{font-size:18px;line-height:1.4;font-weight:700;
margin:0 0 var(--rq-s2);color:var(--rq-danger);}}
[class*="st-key-notice-"]{{background:var(--rq-danger-soft);border-radius:var(--rq-r-lg);
padding:var(--rq-s4);max-width:62ch;}}
[class*="st-key-notice-"] [data-testid="stVerticalBlock"]{{gap:var(--rq-s3);}}
[class*="st-key-notice-"] button{{background:var(--rq-accent);color:var(--rq-surface);
border:0;box-shadow:none;min-height:48px;padding:0 var(--rq-s6);width:auto;}}
[class*="st-key-notice-"] button:hover{{background:var(--rq-accent-strong);color:var(--rq-surface);}}
[class*="st-key-notice-"] button p{{font-size:14px;font-weight:700;}}

/* Progress and writing — one live bubble, no skeleton, no fake percentage */
.rq-progress-label{{margin:0;color:var(--rq-muted);font-size:16px;line-height:1.55;
max-width:62ch;}}
.rq-dots{{display:flex;gap:var(--rq-s2);margin-top:var(--rq-s3);}}
.rq-dots span{{width:6px;height:6px;border-radius:50%;background:var(--rq-accent);
animation:rq-dot 1.2s ease-in-out infinite;}}
.rq-dots span:nth-child(2){{animation-delay:.2s;}}
.rq-dots span:nth-child(3){{animation-delay:.4s;}}
@keyframes rq-dot{{0%,100%{{opacity:.35;}}50%{{opacity:1;}}}}
.rq-stream-text{{white-space:pre-wrap;}}
.rq-caret{{display:inline-block;width:2px;height:1em;background:var(--rq-accent);
vertical-align:-.14em;margin-left:2px;animation:rq-caret 1s steps(1,end) infinite;}}
@keyframes rq-caret{{0%,49%{{opacity:1;}}50%,100%{{opacity:0;}}}}
.rq-sr-only{{position:absolute;width:1px;height:1px;overflow:hidden;
clip:rect(0 0 0 0);white-space:nowrap;}}
@media (prefers-reduced-motion:reduce){{
  .rq-dots span,.rq-caret{{animation:none;opacity:1;}}
}}

/* Welcome */
.rq-welcome{{max-width:56ch;padding:var(--rq-s4) 0 var(--rq-s6);}}
.rq-mark{{width:48px;height:48px;border-radius:50%;background:var(--rq-accent);
color:var(--rq-surface);display:grid;place-items:center;font-weight:700;font-size:18px;
margin-bottom:var(--rq-s6);}}
.rq-hello{{font-size:28px;line-height:1.15;letter-spacing:-.02em;margin:0 0 var(--rq-s3);
font-weight:700;}}
.rq-welcome-text{{margin:0;color:var(--rq-muted);font-size:16px;line-height:1.6;}}

/* Context bar */
.st-key-ctx{{background:var(--rq-accent-soft);border-radius:var(--rq-r-lg);
padding:var(--rq-s3) var(--rq-s3) var(--rq-s3) var(--rq-s4);}}
.st-key-ctx [data-testid="stHorizontalBlock"]{{align-items:center;gap:var(--rq-s3);}}
.st-key-ctx [data-testid="stColumn"]:last-child [data-testid="stElementContainer"]{{
display:flex;justify-content:flex-end;}}
.rq-context{{display:flex;align-items:baseline;gap:var(--rq-s3);flex-wrap:wrap;
color:var(--rq-accent-ink);font-size:15px;line-height:1.5;}}
.rq-context-label{{font-weight:600;}}
.rq-context-title{{font-size:16px;font-weight:700;min-width:0;max-width:100%;
overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}}
.st-key-clear-ctx button{{background:transparent;color:var(--rq-accent-ink);border:0;
box-shadow:none;min-height:44px;padding:0 var(--rq-s2);width:auto;
text-decoration:underline;text-underline-offset:3px;}}
.st-key-clear-ctx button:hover{{background:transparent;color:var(--rq-accent-ink);}}
.st-key-clear-ctx button p{{font-size:13px;font-weight:700;}}

/* Chips */
[class*="st-key-chips"] [data-testid="stHorizontalBlock"]{{align-items:flex-start;gap:var(--rq-s2);}}
[class*="st-key-chips"] button{{background:var(--rq-surface);color:var(--rq-accent-ink);border:0;
box-shadow:none;border-radius:var(--rq-pill);min-height:44px;padding:0 var(--rq-s4);
width:auto;}}
[class*="st-key-chips"] button:hover{{background:var(--rq-accent-soft);color:var(--rq-accent-ink);}}
[class*="st-key-chips"] button p{{font-size:14px;font-weight:600;}}

/* Composer */
[data-testid="stChatInput"]{{background:transparent;border:0;box-shadow:none;padding:0;}}
[data-testid="stChatInput"] > div{{background:transparent;border:0;box-shadow:none;
padding:0;}}
[data-testid="stChatInput"] > div > div{{background:transparent;border:0;border-radius:0;
box-shadow:none;min-height:48px;padding:0;gap:var(--rq-s3);}}
[data-testid="stChatInput"] textarea{{background:var(--rq-ground);color:var(--rq-ink);
border:0;border-radius:var(--rq-r);font-size:16px;min-height:48px;max-height:48px;
white-space:pre;overflow:hidden;
padding:var(--rq-s3) var(--rq-s4);}}
[data-testid="stChatInput"] textarea::placeholder{{color:var(--rq-muted);opacity:1;}}
[data-testid="stChatInputSubmitButton"]{{background:var(--rq-accent);color:var(--rq-surface);
border:0;border-radius:var(--rq-r);height:48px;min-height:48px;width:auto;
padding:0 var(--rq-s6);}}
[data-testid="stChatInputSubmitButton"]:hover{{background:var(--rq-accent-strong);}}
[data-testid="stChatInputSubmitButton"] svg{{display:none;}}
[data-testid="stChatInputSubmitButton"]::after{{content:"Kirim";font-size:14px;
font-weight:700;color:var(--rq-surface);}}

/* Focus and targets */
:focus-visible{{outline:3px solid var(--rq-accent)!important;outline-offset:2px!important;}}
[data-testid="stChatInput"] textarea:focus-visible,
[data-testid="stChatInputSubmitButton"]:focus-visible{{
outline:3px solid var(--rq-accent)!important;outline-offset:2px!important;}}
.stApp button{{box-shadow:none;}}

@media (max-width:420px){{
  [data-testid="stChatInput"] > div > div{{flex-direction:column;align-items:stretch;}}
  [data-testid="stChatInputSubmitButton"]{{width:100%;justify-content:center;}}
}}

@media (max-width:820px){{
  .stMainBlockContainer,.block-container{{padding:60px var(--rq-s4) var(--rq-s4);}}
  [data-testid="stToolbar"]{{visibility:visible;height:60px;background:var(--rq-ground);}}
  [data-testid="stToolbar"] > div,[data-testid="stToolbar"] > div > div{{
  visibility:visible;height:auto;}}
  [data-testid="stToolbar"] button{{background:var(--rq-surface);color:var(--rq-ink);
  border-radius:var(--rq-r);min-height:44px;min-width:44px;}}
  [data-testid="stBottomBlockContainer"]{{padding:var(--rq-s3) var(--rq-s4) var(--rq-s4);}}
  .st-key-thread,div.st-key-thread{{height:calc(100dvh - 230px)!important;min-height:240px;overflow-y:auto!important;}}
  .rq-app-title{{font-size:20px;}}
  .rq-recipe-title,.rq-hello{{font-size:24px;}}
  .rq-ingredients{{column-count:1;}}
  .rq-row{{grid-template-columns:32px minmax(0,1fr);}}
  .rq-avatar{{width:32px;height:32px;font-size:13px;}}
  [class*="st-key-chips-"] [data-testid="stHorizontalBlock"],
  [class*="st-key-chips"] [data-testid="stHorizontalBlock"]{{flex-wrap:wrap;}}
}}
.rq-user-img{{display:block;max-width:220px;max-height:180px;border-radius:10px;margin-bottom:6px;object-fit:cover;}}
</style>"""
