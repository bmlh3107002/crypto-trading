import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Card } from "../ui/Card";

export const SECTIONS = ["account", "bot", "positions", "pnl", "closed", "numbers"] as const;
export type Section = (typeof SECTIONS)[number];
export interface Block {
  desc?: ReactNode;
  actions?: ReactNode;
  body: ReactNode;
}

/** Khung chung của tiền thật và tiền giả (DEC-86): cùng sáu khối, cùng thứ tự, cùng tên; chỉ số liệu khác nhau.
 * ``badge`` ghi loại tiền ở **mọi** khối, để cuộn tới đâu cũng biết đang xem tiền nào. */
export function MoneyFrame({ blocks, badge }: { blocks: Record<Section, Block>; badge: ReactNode }) {
  const { t } = useTranslation();
  return SECTIONS.map((k) => (
    <Card
      key={k}
      className="money-block"
      title={t(`money.section.${k}`)}
      description={blocks[k].desc}
      actions={
        <div className="money-block__actions">
          {blocks[k].actions}
          {badge}
        </div>
      }
    >
      {blocks[k].body}
    </Card>
  ));
}

export type BannerTone = "info" | "warn" | "error";
export function Banner({ tone, children }: { tone: BannerTone; children: ReactNode }) {
  return (
    <div className={`banner banner--${tone}`} role={tone === "error" ? "alert" : "status"}>
      <div className="banner__body">{children}</div>
    </div>
  );
}

export function Item({ name, note, children }: { name: string; note?: ReactNode; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>
        {children} {note && <small>{note}</small>}
      </dd>
    </div>
  );
}
