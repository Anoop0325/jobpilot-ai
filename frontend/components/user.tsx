"use client";

import { createContext, useContext } from "react";
import type { User } from "@/lib/api";

export const UserContext = createContext<User | null>(null);
export const useIsAdmin = () => useContext(UserContext)?.role === "ADMIN";
