import Image from "next/image";

export function Brand() {
  return (
    <span className="flex items-center gap-2.5 text-[15px] font-semibold tracking-tight">
      <Image src="/icon.svg" alt="" width={26} height={26} unoptimized />
      Campus Knowledge
    </span>
  );
}
