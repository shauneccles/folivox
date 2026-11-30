import { copy } from "../copy";

export function Ended() {
  return (
    <main className="mx-auto grid min-h-svh max-w-[680px] place-items-center px-4 text-center">
      <p role="alert" className="font-serif text-2xl">{copy.ended}</p>
    </main>
  );
}
