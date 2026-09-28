"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

export default function AuthGuard({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const originalFetch = window.fetch.bind(window);
    window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
      const token = localStorage.getItem("xymphony_access_token");
      const headers = new Headers(init?.headers);
      if (token) headers.set("Authorization", `Bearer ${token}`);
      const project = localStorage.getItem("xymphony_project_id");
      const rawUrl = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      const url = project ? rawUrl.replace("00000000-0000-4000-8000-000000000002", project) : rawUrl;
      return originalFetch(url, { ...init, headers });
    };
    if (pathname !== "/login" && !localStorage.getItem("xymphony_access_token")) router.replace("/login");
    else setReady(true);
  }, [pathname, router]);
  return ready || pathname === "/login" ? children : null;
}
