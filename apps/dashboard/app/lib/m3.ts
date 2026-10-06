"use client";

import { useCallback, useEffect, useState } from "react";
import { projectRequest } from "./api";

type Member = { user_id: string; role: string };

export function useProjectWriteAccess() {
  const [canWrite, setCanWrite] = useState(false);
  const [roleLoading, setRoleLoading] = useState(true);
  const [roleError, setRoleError] = useState("");
  const refreshRole = useCallback(async () => {
    setRoleLoading(true);
    setRoleError("");
    try {
      const members = await projectRequest<Member[]>("/memberships");
      const userId = localStorage.getItem("xymphony_user_id");
      const member = members.find((item) => item.user_id === userId);
      setCanWrite(Boolean(member && member.role !== "viewer"));
    } catch (error) {
      setCanWrite(false);
      setRoleError(error instanceof Error ? error.message : "Unable to check project role");
    } finally {
      setRoleLoading(false);
    }
  }, []);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- Fetch project membership after mount.
  useEffect(() => { void refreshRole(); }, [refreshRole]);
  return { canWrite, roleLoading, roleError };
}
