import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { ImageResponse } from "next/og";

export const size = { width: 64, height: 64 };
export const contentType = "image/png";

export default async function Icon() {
  const mark = await readFile(join(process.cwd(), "assets/meridian-mark.png"));
  return new ImageResponse(<div style={{
    width: 64, height: 64, display: "flex", borderRadius: 16, backgroundColor: "#101114",
    backgroundImage: `url(data:image/png;base64,${mark.toString("base64")})`,
    backgroundSize: "100% 100%", backgroundRepeat: "no-repeat",
  }} />, size);
}
