import { copy } from "../copy";

export function Ended() {
  return (
    <main>
      <p role="alert">{copy.ended}</p>
    </main>
  );
}
