"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

if (typeof window !== "undefined") {
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const token = localStorage.getItem("xymphony_access_token");
    const headers = new Headers(init?.headers);
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const response = await originalFetch(input, { ...init, headers });
    if (response.status === 401 && window.location.pathname !== "/login") {
      window.dispatchEvent(new Event("xymphony-auth-expired"));
    }
    return response;
  };
}

export default function AuthGuard({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const handleExpired = () => {
      localStorage.removeItem("xymphony_access_token");
      router.replace("/login");
    };
    window.addEventListener("xymphony-auth-expired", handleExpired);
    if (pathname !== "/login" && (!localStorage.getItem("xymphony_access_token") || !localStorage.getItem("xymphony_project_id"))) {
      router.replace("/login");
    } else {
      setReady(true);
    }
    return () => window.removeEventListener("xymphony-auth-expired", handleExpired);
  }, [pathname, router]);

  return ready || pathname === "/login" ? children : null;
}
