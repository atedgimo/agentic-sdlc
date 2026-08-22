import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter, Route, Routes } from "react-router"
import "./index.css"
import { AppShell } from "@/components/shell/AppShell"
import { AppProvider } from "@/lib/store"
import { Agents } from "@/pages/Agents"
import { Audit } from "@/pages/Audit"
import { Clearance } from "@/pages/Clearance"
import { Cost } from "@/pages/Cost"
import { FileRequest } from "@/pages/FileRequest"
import { Fleet } from "@/pages/Fleet"
import { Strips } from "@/pages/Strips"
import { Triage } from "@/pages/Triage"

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <AppProvider>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<Fleet />} />
            <Route path="strips/:id?" element={<Strips />} />
            <Route path="clearance/:id?" element={<Clearance />} />
            <Route path="triage/:id" element={<Triage />} />
            <Route path="file" element={<FileRequest />} />
            <Route path="agents" element={<Agents />} />
            <Route path="cost" element={<Cost />} />
            <Route path="audit" element={<Audit />} />
          </Route>
        </Routes>
      </AppProvider>
    </BrowserRouter>
  </StrictMode>,
)
