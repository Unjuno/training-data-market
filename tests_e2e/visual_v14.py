"""Browser regressions for the game-first visual hierarchy and first-action affordance."""
import asyncio, os
from pathlib import Path
from playwright.async_api import async_playwright
from tests_e2e.ux_flow import page_setup

async def main():
    evidence=Path(os.getenv('TDM_ARTIFACT_DIR',str(Path(__file__).resolve().parents[1]/'artifacts'/'release')))
    evidence.mkdir(parents=True,exist_ok=True)
    async with async_playwright() as p:
        browser=await p.chromium.launch(executable_path=os.getenv('TDM_CHROMIUM_EXECUTABLE'),headless=True,args=['--no-sandbox'])
        for width in (390,820,1440):
            page=await page_setup(browser,width)
            overflow=await page.evaluate('document.documentElement.scrollWidth>innerWidth')
            assert not overflow,f'{width}: horizontal overflow'
            explore_top=await page.locator('#explore').evaluate('(e)=>e.getBoundingClientRect().top+scrollY')
            assert explore_top < (1550 if width==390 else 1300),f'{width}: explorer pushed too far: {explore_top}'
            if width==390:
                metrics=await page.evaluate('''() => ({cols:getComputedStyle(document.querySelector('.summary-metrics')).gridTemplateColumns.split(' ').length,values:[...document.querySelectorAll('.summary-metric strong')].map(e=>({value:e.textContent,width:e.getBoundingClientRect().width,height:e.getBoundingClientRect().height}))})''')
                assert metrics['cols']==2,metrics
                assert all(x['height']<40 for x in metrics['values']),metrics
                assert await page.locator('.mobile-vote-link').get_attribute('href')=='#explore'
                await page.locator('.sample-card .select-button').first.click()
                await page.wait_for_function('document.getElementById("my-count").textContent.trim()==="1 / 10"')
                assert await page.locator('.mobile-vote-link').get_attribute('href')=='#vote-panel'
            print(f'{width}: explorer top {explore_top:.0f}px; overflow {overflow}')
            # Clicking a card scrolls it into view. Reset explicitly so the
            # artifact called "top" always proves the first-screen layout.
            await page.evaluate("window.scrollTo({top:0,left:0,behavior:'instant'})")
            await page.wait_for_function('Math.abs(scrollY)<1 && Math.abs(scrollX)<1')
            await page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
            await page.screenshot(path=str(evidence/f'tdm-live-{width}-top.png'),animations='disabled')
            await page.screenshot(path=str(evidence/f'tdm-live-{width}-full.png'),full_page=True,animations='disabled')
            # Capture a normal gallery viewport; an element screenshot of the
            # entire workspace also includes a long ballot and sticky overlays.
            await page.evaluate("window.scrollTo({top:document.getElementById('explore').getBoundingClientRect().top+scrollY,left:0,behavior:'instant'})")
            await page.wait_for_function("Math.abs(document.getElementById('explore').getBoundingClientRect().top)<1")
            await page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
            await page.screenshot(path=str(evidence/f'tdm-live-{width}-gallery.png'),animations='disabled')
            await page.close()
        await browser.close()

if __name__=='__main__':
    asyncio.run(main())
