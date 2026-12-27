"""Is this text really the page? Servers often answer 200 with something else: a bot check, a login, an error, menus without content.

Mentioning a CAPTCHA proves nothing, since articles do it too. What gives such a page away is that nothing else is left once its
own phrases are taken out."""
import re
from collections import Counter

MENUS = "Only menus or labels arrived. The content of this page probably needs JavaScript, which is not run here."
DECLARED = ("The text of this page did not arrive, probably because it needs JavaScript, which is not run here. "
            "This is only what the page declares about itself in its code: a description, or a part of it.")
SHELL = "Little text arrived, from a page with much code: its content may be missing, because it may need JavaScript, which is not run here."
FRAMED = "This page only surrounds a PDF, whose text is not here. The PDF is at "        # and its address
LONGEST = 2500          # characters; these pages are short, so anything longer is taken at its word
NEEDS_JS = "a notice that it needs JavaScript"
LEFT = 90               # characters of real sentences that make it a page after all

REASONS = [(why, re.compile(re.sub(r"\n\s*", "", words), re.I)) for why, words in [
    ("a bot check", r"""\b(verif|confirm|prov|check|make sure)\w*\W+(that |if )?(you|your (browser|connection)|it'?s really you)|not (being )?a (ro)?bot
        |are you (a )?(human|robot)|you are (a )?human|captcha|unusual (traffic|activity)|automat(ed|ion) (tools?|requests?|queries|traffic)
        |browser (verification|check)|security (check|verification|of your connection)|(press|click|slide|drag)\b.{0,20}\b(hold|verify|confirm)
        |just a moment|anti-?virus scan on your device|scan across the network|(solve|complete) (the|this) (puzzle|challenge)
        |client challenge|(enable javascript and|javascript and cookies are enabled|you should not see this page)\W*(cookies)?
        |protect\w*\b.{0,60}\b(from|against)\b.{0,60}\b(bots?|botnets?|crawlers?|scrap\w+|malicious|abus\w+|attacks?|spam)\b
        |(comprueb|verific|demuestr|confirm)\w*\s+(de )?que (eres|no eres|es usted)|verificación de seguridad|actividad inusual
        |vérifi\w+ (que )?(vous|votre navigateur)|bestätigen sie, dass sie|sicherheitsüberprüfung|(я|вы) не робот|подтвердите, что
        |安全验证|人机|滑块|验证码|安全检查|ロボットではない|보안 확인|로봇이 아닙니다"""),
    ("a request to slow down", r"too many requests|rate[- ]limit|slow down|demasiadas (solicitudes|peticiones)|请求过于频繁"),
    ("a login form", r"""^#+\W*(sign|log) ?in\W*$|(sign|log) ?in to (continue|your|view|see|access)|to continue to \w+|forg[eo]t\w* (your )?(password|user ?name|email)
        |send my (password|user ?name)|not your computer|private browsing window|you must (be logged|log|sign) ?in|(enter|just enter) your (user ?name|e-?mail)
        |^#+\W*(inicia(r)? sesión|connexion|anmelden|iniciar sessão)\W*$|(olvid|esquec)\w+ (tu|su|la|a) (contraseña|senha)"""),
    (NEEDS_JS, r"""(enable|requires?|needs?|without|activ\w+|habilit\w+|turn on) java ?script|javascript (is |must be )?(required|disabled|enabled|not enabled|to)
        |(couldn|could not|didn|failed)\W*t? ?(to )?load|disable any ad ?blockers?|browser (extension|settings)|(update|upgrade) your browser|unsupported browser
        |^\W*(loading|please wait|cargando|chargement|загружается|загрузка|加载中|読み込み中)\W*$"""),
    ("a \u201cpage not found\u201d", r"""(page|article|file|content|story|product|video|link)s? (you\W{1,3}\w+ looking for|(was |is |could |can)?(not|n'?t) (be )?(found|exist|available)
        |(has been|was|is) (removed|deleted|no longer)|is no longer available|no longer exists?)|^\W*(error )?404\b|couldn\W?t find (the|that|this) page|may have (been )?moved
        |página no encontrada|page (introuvable|non trouvée)|seite nicht gefunden|страница не найдена|页面不存在|ページが見つかりません"""),
    ("a maintenance notice", r"""(site|page|website|we)\b.{0,30}\b(under(going)?|down for|in) (scheduled )?maintenance|maintenance mode|will be (available|back) (soon|shortly)
        |be right back|coming soon|en mantenimiento|wartungsarbeiten"""),
    ("a regional block", r"(not|n.t) (currently )?(available|accessible) (in|from) your (country|region|location|area)|(your|this) (country|region) .{0,30}(blocked|restricted)"),
    ("an error", r"""something went wrong|(unexpected|internal|server|application) error|error occurred|access (is |was )?denied|(do not|don.t) have permission|temporarily unavailable
        |^\W*(forbidden|error)\W*$|has been (blocked|denied)|algo (salió|ha ido) mal|acceso denegado"""),
    ("a parked domain", r"domain (name )?(is |may be )?(for sale|parked|has expired)|buy this domain|related searches:|dominio en venta"),
    ("a cookie notice", r"(we|website|site) uses? cookies|cookies and similar tech|(consent|agree) to (the|our) use of cookies|accept (all )?cookies"),
]]
# Neither here nor there: goes with any of the above.
FURNITURE = re.compile(r"(request|reference|ray|incident|support|event|error)\W{0,2}(id|code|number)\b|try again|thank you for your patience|refresh|reload"
                       r"|contact (us|support)|home ?page|search box|privacy policy|terms of (use|service)|©|copyright|all rights reserved|^\W*https?://\S+\W*$", re.I)
# This one explains itself in several paragraphs, so its words are not enough to tell it from an article.
WALL = re.compile(rb"<script[^>]{0,200}(anubis_challenge|/\.within\.website/x/cmd/anubis/)")
SENTENCE = re.compile(r"(?<=[.!?…。！？])\s+|\n+")
WIDE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
PREVIEW = re.compile(r"(subscribe|sign up|register|log ?in|join|sign in)\b.{0,40}\b(to|and) (continue|keep|finish) reading|to (continue|keep) reading this (article|story)"
                     r"|(read|unlock|access|view) the (full|entire|complete|whole|rest of (the|this)) (article|story|document|text|report)\b.{0,60}\b(subscri|sign|log|regist|member|account)"
                     r"|(subscri|sign|log|regist|member|account)\w*\b.{0,60}\b(read|unlock|access|view) the (full|entire|complete|whole|rest)"
                     r"|this (preview|excerpt) shows|preview of (a )?subscri\w+ content|you.ve read \w+ of your|suscríbe\w+ para (seguir|continuar) leyendo", re.I)


def _weight(s):
    """How much a sentence counts as content: labels and menu entries, nothing."""
    s = s.strip()
    wide = len(WIDE.findall(s))
    return len(s) if s.startswith("|") or len(s) >= 45 or wide >= 12 or re.search(r"\d|\w:\W+\w", s) else 0


def not_the_page(title, text):
    """What came instead of the page, or None."""
    if len(text) > LONGEST:
        return None
    left, found = 0, Counter()
    for s in SENTENCE.split(text):
        if why := [name for name, r in REASONS if r.search(s)]:
            found.update(why)
        elif not FURNITURE.search(s) and s.strip() != title.strip():
            left += _weight(s)
    if left > LEFT or not found:
        return None
    return found.most_common(1)[0][0]       # on a tie, the first one found, and REASONS puts the most specific first


def only_menus(text):
    """Labels but no content."""
    return len(text) <= LONGEST and sum(map(_weight, SENTENCE.split(text))) < LEFT


def preview(text, visible):
    """The page itself says that it only shows a part. In a long text, that is an advert for something else."""
    return len(text) <= 2 * LONGEST and bool(PREVIEW.search(visible))
