import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const currentFile = fileURLToPath(import.meta.url);
const rootDir = path.resolve(path.dirname(currentFile), "..");
const outputDir = path.resolve(rootDir, "docs", "assets");
const targetUrl = process.env.CAPTURE_BASE_URL || "http://localhost:8888/static/DigitalHumanTutor.html";

async function ensureDir(dir) {
  await fs.mkdir(dir, { recursive: true });
}

async function waitForDialogFrame(page, timeoutMs = 20000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const frame = page
      .frames()
      .find((item) => item.url().includes("DigitalHumanTutorDialog.html"));
    if (frame) {
      return frame;
    }
    await page.waitForTimeout(300);
  }
  throw new Error("Timed out waiting for dialog iframe.");
}

async function waitForChatResponse(frame, timeoutMs = 30000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const stats = await frame.evaluate(() => {
      const aiMessages = Array.from(document.querySelectorAll(".message.ai .message-content"));
      const userMessages = Array.from(document.querySelectorAll(".message.user .message-content"));
      const lastAi = aiMessages.at(-1);
      return {
        aiCount: aiMessages.length,
        userCount: userMessages.length,
        lastAiLength: lastAi ? (lastAi.textContent || "").trim().length : 0,
      };
    });

    if (stats.userCount >= 1 && stats.aiCount >= 2 && stats.lastAiLength >= 24) {
      return stats;
    }
    await frame.waitForTimeout(500);
  }

  return null;
}

async function capture() {
  await ensureDir(outputDir);

  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({
    viewport: { width: 1560, height: 1080 },
    deviceScaleFactor: 1.5,
  });

  try {
    await page.goto(targetUrl, { waitUntil: "domcontentloaded", timeout: 30000 });
    await page.waitForSelector("#controlPanel", { timeout: 20000 });
    await page.waitForFunction(
      () => {
        const mode = document.querySelector("#runtimeModeText");
        return mode && !/检测中/.test(mode.textContent || "");
      },
      { timeout: 20000 }
    );
    await page.waitForTimeout(2500);

    const controlPanel = page.locator("#controlPanel");
    await controlPanel.screenshot({
      path: path.join(outputDir, "competition-control-panel.png"),
    });

    const dialogFrame = await waitForDialogFrame(page);
    await dialogFrame.waitForSelector(".quick-prompt", { timeout: 20000 });
    await dialogFrame.waitForTimeout(1500);

    const pageBanner = page.locator("#screen2");
    await pageBanner.screenshot({
      path: path.join(outputDir, "competition-dialog-initial.png"),
    });

    await dialogFrame.locator(".quick-prompt").first().click();
    await waitForChatResponse(dialogFrame);
    await dialogFrame.waitForTimeout(2000);

    await pageBanner.screenshot({
      path: path.join(outputDir, "competition-dialog-conversation.png"),
    });

    await page.screenshot({
      path: path.join(outputDir, "competition-overview.png"),
      fullPage: false,
    });
  } finally {
    await browser.close();
  }
}

capture().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
