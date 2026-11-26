import {
  Bot,
  Code2,
  Compass,
  FileSearch,
  FlaskConical,
  ListTodo,
  MessageSquareText,
  Scale,
  Search,
  Shield,
  Sparkles,
  Users,
  type LucideIcon,
} from "lucide-react";

const ICONS: Record<string, LucideIcon> = {
  bot: Bot,
  code: Code2,
  compass: Compass,
  search: Search,
  file_search: FileSearch,
  flask: FlaskConical,
  list: ListTodo,
  message: MessageSquareText,
  scale: Scale,
  shield: Shield,
  sparkles: Sparkles,
  users: Users,
};

export function modeIcon(name?: string | null): LucideIcon {
  if (!name) return Sparkles;
  return ICONS[name] ?? Sparkles;
}
