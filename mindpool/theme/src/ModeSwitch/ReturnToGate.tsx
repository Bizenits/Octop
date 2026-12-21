/** Sends the dashboard on to a remembered Mindpool page after login. */
import { useEffect, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { consumeReturnTo } from "../mindpool/returnTo";

export default function ReturnToGate({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  useEffect(() => {
    const path = consumeReturnTo();
    if (path) navigate(path, { replace: true });
  }, [navigate]);
  return <>{children}</>;
}
