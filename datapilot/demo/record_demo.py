"""Record a demo video + screenshots of the running DataPilot app with Playwright."""
import logging
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("demo")
URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8501"
OUT = Path(__file__).parent / "output"
WAIT_MS = 300_000


FIND_SCROLLER = """() => {
  const els = [...document.querySelectorAll('section, div')].filter(e => {
    const s = getComputedStyle(e);
    return /(auto|scroll)/.test(s.overflowY) && e.scrollHeight > e.clientHeight + 20
      && !e.closest('[data-testid="stSidebar"]');
  });
  els.sort((a, b) => b.clientHeight - a.clientHeight);
  return els[0] || document.scrollingElement;
}"""


def scroll_to(page: Page, fraction: float) -> None:
    page.evaluate(f"""() => {{ const el = ({FIND_SCROLLER})();
        el.scrollTo({{top: el.scrollHeight * {fraction}, behavior: 'smooth'}}); }}""")
    page.wait_for_timeout(1800)


def scroll(page: Page, to: str = "bottom") -> None:
    """Smoothly scroll Streamlit's main area so the video shows the whole conversation."""
    scroll_to(page, 1.0 if to == "bottom" else 0.0)


def walk_through(page: Page, steps: int = 8) -> None:
    """Scroll from top to bottom slowly so viewers can read the agents' messages."""
    scroll(page, "top")
    for i in range(1, steps + 1):
        scroll_to(page, i / steps)


def ask(page: Page, question: str) -> None:
    box = page.get_by_placeholder("Ask a question, or a follow-up after an answer")
    box.click()
    box.type(question, delay=25)
    box.press("Enter")
    page.get_by_text("Agents are working...").wait_for(state="visible", timeout=30_000)
    log.info("Asked: %s", question)
    page.get_by_text("Agents are working...").wait_for(state="hidden", timeout=WAIT_MS)
    page.wait_for_timeout(2500)


def load_sample(page: Page, name: str) -> None:
    sidebar = page.locator('[data-testid="stSidebar"]')
    sidebar.locator('[data-testid="stSelectbox"]').click()
    page.get_by_role("option", name=name).click()
    sidebar.get_by_role("button", name="Use sample data").click()
    page.get_by_placeholder("Ask a question, or a follow-up after an answer").wait_for(timeout=30_000)
    page.wait_for_timeout(2000)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1366, "height": 860},
                                  record_video_dir=str(OUT), record_video_size={"width": 1366, "height": 860})
        page = ctx.new_page()
        page.goto(URL)
        page.get_by_text("DataPilot: Self-Correcting Data Analyst").wait_for(timeout=60_000)
        page.wait_for_timeout(2000)
        page.screenshot(path=OUT / "01_start.png")

        # Scene 1: main use case from the brief
        load_sample(page, "sales_2026.csv")
        page.screenshot(path=OUT / "02_data_loaded.png")
        ask(page, "Which category had the biggest revenue drop in September vs August, "
                  "and which region caused most of it?")
        walk_through(page)
        page.screenshot(path=OUT / "03_answer_and_charts.png")
        scroll(page, "bottom")
        page.screenshot(path=OUT / "04_bottom.png")

        # Scene 2: human approval + follow-up in the same session
        page.get_by_role("button", name="Approve answer").click()
        page.wait_for_timeout(2000)
        page.screenshot(path=OUT / "05_approved.png")
        ask(page, "Which product generated the highest profit in September?")
        walk_through(page, steps=5)
        scroll(page, "bottom")
        page.screenshot(path=OUT / "06_followup_answer.png")

        # Scene 3: messy data -> agents fix their own code
        load_sample(page, "sales_messy.csv")
        ask(page, "Which region made the most profit?")
        walk_through(page)
        page.screenshot(path=OUT / "07_messy_self_correction.png")
        scroll(page, "bottom")
        page.screenshot(path=OUT / "08_messy_answer.png")

        video = page.video
        ctx.close()
        browser.close()
        final = OUT / "datapilot_demo.webm"
        Path(video.path()).replace(final)
        log.info("Saved %s", final)


if __name__ == "__main__":
    main()
