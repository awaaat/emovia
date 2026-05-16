import React from 'react';
const TypingIndicator: React.FC<{ users?: string[] }> = ({ users }) => (
  <div className="typing-indicator">{users?.join(', ')} is typing...</div>
);
export default TypingIndicator;
