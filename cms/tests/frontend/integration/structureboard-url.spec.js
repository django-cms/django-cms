// @ts-check
const { test, expect } = require('./helpers/fixtures');

const NARROW = { width: 800, height: 900 };
const WIDE = { width: 1280, height: 1024 };

const switcher = '.cms-toolbar-item-cms-mode-switcher a';

// Regression coverage for #9029: a full-width structure board moves the
// address bar to the structure endpoint, and closing the board has to move it
// back - otherwise a reload reopens the full-width board.
test.describe('structure board and the address bar', () => {
  let errors;

  test.beforeEach(async ({ cms, page }) => {
    errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => {
      if (message.type() === 'error') {
        errors.push(message.text());
      }
    });

    await cms.login();
    await cms.addPage({ title: `Structure url ${Date.now()}` });
    await cms.enterEditMode();
  });

  test('closing a full-width board restores the edit url', async ({ page }) => {
    const editUrl = page.url();

    expect(editUrl).toContain('/edit/');

    await page.setViewportSize(NARROW);
    await page.click(switcher);
    await expect(page.locator('.cms-structure')).toBeVisible();
    await expect(page).toHaveURL(/\/structure\//);

    await page.click(switcher);
    await expect(page.locator('.cms-structure')).toBeHidden();
    await expect(page).toHaveURL(editUrl);

    await page.setViewportSize(WIDE);
    await page.reload();
    await page.waitForSelector('.cms-ready');
    await expect(page).toHaveURL(editUrl);
    await expect(page.locator('.cms-structure')).toBeHidden();
    expect(errors).toEqual([]);
  });

  test('a page loaded with the full-width board can be closed and reopened', async ({ page }) => {
    const editUrl = page.url();

    await page.goto(editUrl.replace('/edit/', '/structure/'));
    await page.waitForSelector('.cms-ready');
    await expect(page.locator('.cms-structure')).toBeVisible();
    await expect(page.locator('.cms-structure')).not.toHaveClass(/cms-structure-condensed/);

    await page.click(switcher);
    await expect(page.locator('.cms-structure')).toBeHidden();
    await expect(page).toHaveURL(editUrl);
    await page.waitForLoadState('networkidle');

    // reopening on a wide screen shows the condensed board next to the content
    await page.click(switcher);
    await expect(page.locator('.cms-structure')).toBeVisible();
    await expect(page.locator('.cms-structure')).toHaveClass(/cms-structure-condensed/);
    await expect(page).toHaveURL(editUrl);

    await page.click(switcher);
    await expect(page.locator('.cms-structure')).toBeHidden();
    expect(errors).toEqual([]);
  });

  test('closing a board loaded full-width runs the page scripts once', async ({ page }) => {
    const editUrl = page.url();
    const scripts = `
      <script>
        window.__inline = (window.__inline || 0) + 1;
        document.addEventListener('DOMContentLoaded', () => {
          window.__ready = (window.__ready || 0) + 1;
        });
      </script>
      <script src="/__site.js"></script>
      <script type="module">window.__module = (window.__module || 0) + 1;</script>`;

    // give the page some javascript of its own, as a site's templates would
    await page.route(url => url.pathname.endsWith('/__site.js'), route => route.fulfill({
      contentType: 'application/javascript',
      body: 'window.__external = (window.__external || 0) + 1;'
    }));
    await page.route(url => url.pathname.includes('/edit/'), async route => {
      const response = await route.fetch();
      const body = (await response.text()).replace('</body>', `${scripts}</body>`);

      await route.fulfill({ response, body });
    });

    await page.goto(editUrl.replace('/edit/', '/structure/'));
    await page.waitForSelector('.cms-ready');
    await page.click(switcher);
    await expect(page.locator('.cms-structure')).toBeHidden();

    await expect.poll(() => page.evaluate(() => window.__ready)).toBe(1);
    await page.waitForLoadState('networkidle');
    expect(await page.evaluate(() => ({
      inline: window.__inline,
      external: window.__external,
      module: window.__module,
      ready: window.__ready
    }))).toEqual({ inline: 1, external: 1, module: 1, ready: 1 });
    expect(errors).toEqual([]);
  });

  test('closing a board loaded full-width runs head scripts before body scripts', async ({ page }) => {
    const editUrl = page.url();

    await page.route(url => url.pathname.endsWith('/__lib.js'), route => route.fulfill({
      contentType: 'application/javascript',
      body: 'window.__lib = 1;'
    }));
    await page.route(url => url.pathname.includes('/edit/'), async route => {
      const response = await route.fetch();
      // a library in the head, and a body script that needs it right away
      const body = (await response.text())
        .replace('</head>', '<script src="/__lib.js"></script></head>')
        .replace('</body>', '<script>window.__seen = (window.__seen || []).concat(typeof window.__lib);</script></body>');

      await route.fulfill({ response, body });
    });

    await page.goto(editUrl.replace('/edit/', '/structure/'));
    await page.waitForSelector('.cms-ready');
    await page.click(switcher);
    await expect(page.locator('.cms-structure')).toBeHidden();

    await expect.poll(() => page.evaluate(() => window.__seen)).toEqual(['number']);
    await page.waitForLoadState('networkidle');
    expect(await page.evaluate(() => window.__seen)).toEqual(['number']);
    expect(errors).toEqual([]);
  });

  test('closing a board loaded full-width waits for cross-origin scripts', async ({ page }) => {
    const editUrl = page.url();
    const cdn = 'http://cdn.cms-test.invalid/library.js';
    const scripts = `
      <script src="${cdn}"></script>
      <script type="text/javascript" src="${cdn}?typed"></script>`;
    const library = `
      window.__cdn = (window.__cdn || 0) + 1;
      document.addEventListener('DOMContentLoaded', () => {
        window.__cdnReady = (window.__cdnReady || 0) + 1;
      });`;

    await page.route(url => url.hostname === 'cdn.cms-test.invalid', async route => {
      // a CDN is never as fast as the local test server
      await new Promise(resolve => setTimeout(resolve, 300));
      await route.fulfill({ contentType: 'application/javascript', body: library });
    });
    await page.route(url => url.pathname.includes('/edit/'), async route => {
      const response = await route.fetch();
      const body = (await response.text())
        .replace('</head>', `<script src="${cdn}?head"></script></head>`)
        .replace('</body>', `${scripts}</body>`);

      await route.fulfill({ response, body });
    });

    await page.goto(editUrl.replace('/edit/', '/structure/'));
    await page.waitForSelector('.cms-ready');
    await page.click(switcher);
    await expect(page.locator('.cms-structure')).toBeHidden();

    // every script ran once and was there in time for the refresh events
    await expect.poll(() => page.evaluate(() => window.__cdnReady)).toBe(3);
    await page.waitForLoadState('networkidle');
    expect(await page.evaluate(() => ({ runs: window.__cdn, ready: window.__cdnReady })))
      .toEqual({ runs: 3, ready: 3 });
    expect(await page.locator('script[type="text/cms-held-back"]').count()).toBe(0);
    expect(errors).toEqual([]);
  });
});
