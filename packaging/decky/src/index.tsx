import { callable, definePlugin, toaster } from "@decky/api";
import { PanelSection, PanelSectionRow, ToggleField, staticClasses } from "@decky/ui";
import { useEffect, useState } from "react";
import { FaGlasses } from "react-icons/fa";

type Status = { running: boolean; wanted: boolean; restarts: number; message: string; log: string[] };

const getStatus = callable<[], Status>("status");
const startStream = callable<[], Status>("start");
const stopStream = callable<[], Status>("stop");

const POLL_MS = 1000;

function Content() {
  const [status, setStatus] = useState<Status>({ running: false, wanted: false, restarts: 0, message: "", log: [] });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    const refresh = () =>
      getStatus()
        .then((next) => alive && setStatus(next))
        .catch(() => undefined);
    refresh();
    const timer = setInterval(refresh, POLL_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  const toggle = async (on: boolean) => {
    setBusy(true);
    try {
      setStatus(await (on ? startStream() : stopStream()));
    } catch (error) {
      toaster.toast({ title: "Eyepiece", body: String(error) });
    } finally {
      setBusy(false);
    }
  };

  const failed = !status.wanted && status.message !== "";

  return (
    <PanelSection title="DJI Goggles 3">
      <PanelSectionRow>
        <ToggleField
          label="Stream to goggles"
          description={
            failed ? status.message : status.wanted ? (status.running ? "Streaming the screen over USB" : "Restarting…") : "Off"
          }
          checked={status.wanted}
          disabled={busy}
          onChange={toggle}
        />
      </PanelSectionRow>
      {(status.wanted || failed) && status.log.length > 0 && (
        <PanelSectionRow>
          <div style={{ fontSize: "11px", opacity: 0.75, wordBreak: "break-word", whiteSpace: "pre-wrap" }}>
            {status.log.join("\n")}
          </div>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}

export default definePlugin(() => ({
  name: "Eyepiece",
  titleView: <div className={staticClasses.Title}>Eyepiece</div>,
  content: <Content />,
  icon: <FaGlasses />,
}));
