"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { API_BASE_URL } from "../lib/api";

if (typeof window !== "undefined") {
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(input instanceof Request ? input.url : String(input), window.location.href);
    if (url.pathname.startsWith("/v1/customer/")) return originalFetch(input, init);
    const apiUrl = new URL(API_BASE_URL);
    if (url.origin !== apiUrl.origin || !url.pathname.startsWith("/v1/")) {
      return originalFetch(input, init);
    }
    const token = localStorage.getItem("xymphony_access_token");
    const headers = new Headers(input instanceof Request ? input.headers : init?.headers);
    if (init?.headers) new Headers(init.headers).forEach((value, key) => headers.set(key, value));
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
  const customerRoute = pathname === "/claims/access" || pathname === "/claims/current" || pathname === "/insurance-claims" || pathname === "/insurance-claims/new";
  useEffect(() => {
    const handleExpired = () => {
      if (customerRoute) return;
      localStorage.removeItem("xymphony_access_token");
      localStorage.removeItem("xymphony_user_id");
      router.replace("/login");
    };
    window.addEventListener("xymphony-auth-expired", handleExpired);
    if (!customerRoute && pathname !== "/login" && (!localStorage.getItem("xymphony_access_token") || !localStorage.getItem("xymphony_project_id"))) {
      router.replace("/login");
    } else {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- Resolve browser-only authentication state on navigation.
      setReady(true);
    }
    return () => window.removeEventListener("xymphony-auth-expired", handleExpired);
  }, [pathname, router, customerRoute]);

  return ready || pathname === "/login" || customerRoute ? children : null;
}
