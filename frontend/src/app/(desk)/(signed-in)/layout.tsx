import { DeskHeader } from "@/components/desk/desk-header";

// Every page in here needs a signed-in desk user: each one asks currentUser(), which
// sends anyone without a live session to /login.
export default function SignedInLayout({ children }: LayoutProps<"/">) {
  return (
    <>
      <DeskHeader />
      <div className="flex min-h-0 flex-1 flex-col">{children}</div>
    </>
  );
}
