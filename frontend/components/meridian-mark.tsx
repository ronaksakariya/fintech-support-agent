import Image from "next/image";
import mark from "@/assets/meridian-mark.png";

export function MeridianMark({ className, sizes = "32px" }: { className: string; sizes?: string }) {
  return <Image alt="" aria-hidden="true" className={`shrink-0 object-contain ${className}`} loading="eager" sizes={sizes} src={mark} />;
}
