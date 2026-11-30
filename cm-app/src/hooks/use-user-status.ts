"use client";

import {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  type ReactNode,
} from "react";
import { createElement } from "react";
import { getWhoAmI } from "@/services/core-api-service";
import { toast } from "sonner";

type UserStatus = "" | "active" | "unauthorized" | "inactive";

interface UserStatusContextValue {
  cmUserStatus: UserStatus;
  cmUserName: string;
  cmUserEmail: string;
}

const UserStatusContext = createContext<UserStatusContextValue>({
  cmUserStatus: "",
  cmUserName: "",
  cmUserEmail: "",
});

export function useUserStatus() {
  return useContext(UserStatusContext);
}

export function UserStatusProvider({ children }: { children: ReactNode }) {
  const [cmUserStatus, setCmUserStatus] = useState<UserStatus>("");
  const [cmUserName, setCmUserName] = useState("");
  const [cmUserEmail, setCmUserEmail] = useState("");

  const checkEnrollment = useCallback(async () => {
    const cached = sessionStorage.getItem("cmUserStatus") as UserStatus;
    if (cached) {
      setCmUserStatus(cached);
      setCmUserName(sessionStorage.getItem("cmUserName") ?? "");
      setCmUserEmail(sessionStorage.getItem("cmUserEmail") ?? "");
      return;
    }

    try {
      const { data } = await getWhoAmI();
      const user = data.results[0];
      if (user.enrolled) {
        sessionStorage.setItem("cmUserID", user.uuid);
        sessionStorage.setItem("cmUserStatus", "active");
        // For the account menu only. Session storage, like the status
        // above, so it goes when the tab does.
        sessionStorage.setItem("cmUserName", user.name ?? "");
        sessionStorage.setItem("cmUserEmail", user.email ?? "");
        setCmUserName(user.name ?? "");
        setCmUserEmail(user.email ?? "");
        setCmUserStatus("active");
      } else {
        toast.error("Please enroll to FABRIC in the Portal first.");
      }
    } catch {
      sessionStorage.setItem("cmUserStatus", "unauthorized");
      setCmUserStatus("unauthorized");
    }
  }, []);

  useEffect(() => {
    checkEnrollment();
  }, [checkEnrollment]);

  return createElement(
    UserStatusContext.Provider,
    { value: { cmUserStatus, cmUserName, cmUserEmail } },
    children
  );
}
