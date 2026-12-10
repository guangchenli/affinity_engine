module mac(input [1:0] A, input [2:0] B, input [3:0] C, output [5:0] R);
  assign R = A*B + C;
endmodule
