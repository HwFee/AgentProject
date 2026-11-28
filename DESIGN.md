# Frontend Interface Design Spec

本仓库前端界面与组件设计遵循以下 5 大核心规范模块及工程落地约定。

## 1. Layout and information

- No boxes inside boxes. No nested cards and no extra dividers.
- No taglines, subtitles, secondary labels or explanatory text.
- Separate levels of content with alignment and spacing, not with text that explains the interface.

## 2. Visuals, color and whitespace

- Overall reference: the minimal style of Apple's website.
- Color ratio: 90% of the area in neutral black, white and gray; 10% in one accent color that marks the core action or key data.
- No gradients, saturated colors, neon colors or cards with complex shadows.
- Weight and lightness contrast: headings bolder and darker, body text lighter and paler.
- More whitespace: set component padding and margins to 1.5 times a typical page. Leave space empty rather than filling it.

## 3. Type, grid and icons

- Font: use Geist everywhere.
- Size and weight: headings 18px and bold (weight 600 or 700); body text 16px or 14px at regular (400) or medium (500) weight.
- Text color: primary text `#181818`, secondary text `#6A6A6A`.
- Spacing grid: every spacing value is a whole multiple of 4px, with no exceptions.
- Corner radius: between 8px and 40px by component size and level (small radius for small buttons, large radius for large dialogs).
- Icons: use the Reicon icon library (`https://reicon.dev/docs`, React package `reicon-react`). Icon glyph 18px, stroke width 1.5px, inside a transparent 24px × 24px frame.

## 4. Interaction and desktop menus

- Show controls by intent: hide secondary action buttons by default; show them when the user hovers, focuses, scrolls near, or starts working in that area.
- Desktop multi-level menus: implement an open delay, a close delay and a safe triangle together. When the pointer moves from parent item A toward submenu B, form a triangle from the current pointer position and the top and bottom corners of submenu B; while the pointer is inside that triangle, keep submenu B open and hold off switching to other items it passes over.

## 5. Render acceptance

- The browser's real rendered result is the standard, not the values computed from code. After writing code, check alignment, line wrapping, whitespace and overlap in the real page.

---

## 本仓库工程落地约定（Tailwind & CSS Tokens）

- **字体栈**：通过 `@fontsource-variable/geist` 本地加载 `Geist Variable`，在 `frontend/src/index.css` 中设为全局主字体，中文字体优雅回退至 `'PingFang SC', 'Microsoft YaHei', sans-serif`。
- **色彩 Token（`frontend/src/index.css`）**：
  - 浅色模式主文本 `--foreground` 对应 `#181818`（`0 0% 9.4%`），次要文本 `--muted-foreground` 对应 `#6A6A6A`（`0 0% 41.6%`），纯净中性白/浅灰表面配单一强调色 `--primary`（`211 100% 45%`），严禁渐变、霓虹色或厚重投影。
  - 暗色模式保持中性炭黑灰 90:10 比例与高可读对比度。
- **4px 栅格**：所有 `p-*`、`px-*`、`py-*`、`m-*`、`gap-*`、`space-y-*` 与圆角 `rounded-*` 必须严格取 4px 整数倍（如 `4/8/12/16/24/32px`，圆角 `8px`–`40px`），禁止出现 `6px`、`10px`、`14px` 等非 4px 倍数（`p-1.5`、`gap-1.5`、`px-2.5`、`rounded-md` 等需统一替换为 `4px`/`8px`/`12px` 档位）。
- **响应式视口字号比例（`frontend/src/index.css`）**：`html` 根字号按桌面视口阶梯缩放（默认 `16px`，`≥1280px` 为 `17px`，`≥1800px` 为 `18px`），以原生 `rem` 驱动全站排版、侧栏与画布等比放大，禁止使用 CSS `zoom`（避免拖拽分栏与划词浮层坐标偏移）。
- **统一图标框（`IconFrame`）**：所有界面图标通过 `frontend/src/components/ui/IconFrame.tsx` 放置在 `1.5rem × 1.5rem`（`h-6 w-6`）透明容器内，内部图标统一 `1.125rem`、`1.5px` 描边，优先使用语义成对的 `reicon-react` 图标（如全屏切换 `Maximize2` / `MinimizeSquare3`、侧栏收展 `SidebarLeft2` / `SidebarRight2`）。
- **禁止原生 `<select>` 错位**：所有下拉选择必须使用 `frontend/src/components/ui/select.tsx`（支持 `size="sm" | "md"`），确保文字垂直居中与暗色/浅色主题一致。
