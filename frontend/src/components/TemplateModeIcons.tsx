import type { ComponentType, SVGProps } from "react";

// テンプレートの作り方を表す印。紙の形にし、作り方の違いを紙の中身で見せる。
// 帳票から作る 3 つは右上の角が折れた紙、既存のテンプレートから作るものは反射の線ときらきらの付いた紙にする。
export type TemplateCreateMode = "SINGLE_IMAGE_EXPERIMENTAL" | "REFERENCE_TEMPLATE" | "SPREADSHEET_TEMPLATE" | "COPY";

type IconProps = SVGProps<SVGSVGElement>;

const EXCEL_GREEN = "#217346";

function IconFrame({ children, ...props }: IconProps) {
  return <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" focusable="false" {...props}>
    {children}
  </svg>;
}

// 右上の角が折れた紙
function FoldedPage() {
  return <>
    <path d="M14 2.5H6.5A1.5 1.5 0 0 0 5 4v16a1.5 1.5 0 0 0 1.5 1.5h11A1.5 1.5 0 0 0 19 20V7.5Z" />
    <path d="M14 2.5V7.5H19Z" fill="currentColor" />
  </>;
}

// 記入済みの紙：手書きの文字を波の線で見せる
function FilledFormIcon(props: IconProps) {
  return <IconFrame {...props}>
    <FoldedPage />
    <path d="M8 11.5q1.25-1.2 2.5 0t2.5 0t2.5 0M8 14.5q1.25-1.2 2.5 0t2.5 0t2.5 0M8 17.5q1.25-1.2 2.5 0t2.5 0" />
  </IconFrame>;
}

// 白紙の紙
function BlankFormIcon(props: IconProps) {
  return <IconFrame {...props}>
    <FoldedPage />
  </IconFrame>;
}

// Excel の紙：緑にして「xlsx」と書く。
// 外から付く文字の色（カードの青など）より先に効くように、中の <g> に緑を付ける。
function XlsxFormIcon(props: IconProps) {
  return <IconFrame {...props}>
    <g color={EXCEL_GREEN} stroke="currentColor">
      <FoldedPage />
      <text x="12" y="16.6" textAnchor="middle" fontSize="6" fontWeight="700" fontFamily="Arial, Helvetica, sans-serif" textLength="11" lengthAdjust="spacingAndGlyphs" fill="currentColor" stroke="none">xlsx</text>
    </g>
  </IconFrame>;
}

// 既存の紙：鏡のような反射の線と、右上のきらきらで、今あるテンプレートから作ることを見せる。
// 横に並ぶ文字と高さがそろうように、紙はほかの印と同じく上下の真ん中（y = 12）に置き、きらきらは紙の右上の角に重ねる。
function CopyTemplateIcon(props: IconProps) {
  return <IconFrame {...props}>
    <rect x="3" y="3.5" width="13.5" height="17" rx="2" />
    <path d="M7.5 7 13 12.5M11.5 6.5 13.5 8.5" strokeWidth={1.4} />
    <path d="M19.6 0.4Q20.05 3.15 22.8 3.6Q20.05 4.05 19.6 6.8Q19.15 4.05 16.4 3.6Q19.15 3.15 19.6 0.4Z" fill="currentColor" strokeWidth={1} />
  </IconFrame>;
}

const ICONS: Record<TemplateCreateMode, ComponentType<IconProps>> = {
  SINGLE_IMAGE_EXPERIMENTAL: FilledFormIcon,
  REFERENCE_TEMPLATE: BlankFormIcon,
  SPREADSHEET_TEMPLATE: XlsxFormIcon,
  COPY: CopyTemplateIcon,
};

export function TemplateModeIcon({ mode, ...props }: IconProps & { mode: TemplateCreateMode }) {
  const Icon = ICONS[mode];
  return <Icon {...props} />;
}
